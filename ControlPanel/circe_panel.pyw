# SPDX-License-Identifier: AGPL-3.0-only
"""Circe desktop control panel. Run directly or use the Windows launcher."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import json
from pathlib import Path
from queue import Empty, Queue
import re
import subprocess
import sys
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from panel_backend import (BridgeProcess, EMBEDDING_DISABLED, EMBEDDING_INHERIT, EMBEDDING_MODELS,
                           FROZEN, PATH_KEYS, PROFILES, RESOURCES, atomic_write, bridge_status,
                           copy_database, create_shortcut, default_python, find_checkout, is_checkout, paths_for, read_profiles,
                           restore_installation, save_profiles, service_status, settings_root, update_installation)

PALETTES = {
    "Rose": ("#fff0f7","#fffbfd","#4f1940","#804269","#ed80b2","#8e265f","#30132d","#f9d2e8"),
    "Plum": ("#211521","#302030","#ffe1f2","#efafcf","#bc558e","#7c245b","#190f20","#573049"),
}
LABELS = {
    "interpreter":"Python executable","bridge":"Bridge folder","foundry":"Foundry module folder",
    "pdf":"PDF library","vault":"Obsidian vault","campaign":"Campaign data folder",
    "isolated":"Dedicated Smoke-test root",
}


class Panel:
    def __init__(self, root):
        self.root = root
        self.root.title("Circe GM • Control Panel")
        self.root.geometry("1010x760")
        self.root.minsize(700,600)
        self.root.protocol("WM_DELETE_WINDOW",self.close)
        self.storage = settings_root()
        self.file = self.storage/"profiles.json"
        self.preferences = self.storage/"preferences.json"
        self.events = Queue()
        self.pool = ThreadPoolExecutor(max_workers=3)
        self.bridge = BridgeProcess(self.emit)
        self.current = "Smoke-test"
        self.restart = self.closing = self.checking = self.working = False
        self.launching = False
        self.managed_version = ""
        self.bridge_exit = ""
        self.bridge_generation = 0
        self.health = {name:{} for name in PROFILES}
        self.health_timer = None
        self.model_catalog = None
        self.loading_models = False
        self.embedding_model = tk.StringVar(value=EMBEDDING_INHERIT)
        self.model_status = tk.StringVar()
        self.theme = tk.StringVar(value="Rose")
        self.periodic_health = tk.BooleanVar(value=False)
        self.checkout = find_checkout()
        try:
            if self.preferences.is_file():
                saved = json.loads(self.preferences.read_text(encoding="utf-8"))
                if saved.get("theme") in PALETTES:
                    self.theme.set(saved["theme"])
                if saved.get("checkout"):
                    self.checkout = Path(saved["checkout"])
                self.periodic_health.set(saved.get("periodic_health") is True)
        except (OSError, ValueError, TypeError, AttributeError) as error:
            self.emit("warning", f"Could not load panel preferences. {error}")
        try:
            self.profiles = read_profiles(self.file)
        except (OSError,ValueError,TypeError,AttributeError) as error:
            self.profiles = {name:dict.fromkeys(PATH_KEYS,"") for name in PROFILES}
            self.emit("error",f"Could not load the saved profiles. {error}")
        for profile in self.profiles.values():
            profile["interpreter"] = profile["interpreter"] or default_python()
        self.logo = tk.PhotoImage(file=RESOURCES/"assets"/"circe.png")
        self.hero_logo = self.logo.subsample(4)
        self.root.iconphoto(True,self.logo)
        self.profile = tk.StringVar(value=self.current)
        self.entries = {key:tk.StringVar() for key in PATH_KEYS}
        self.style = ttk.Style(root)
        self.style.theme_use("clam")
        self.build()
        self.load_fields()
        self.apply_theme()
        self.pump()
        self.schedule_health()

    def build(self):
        shell = ttk.Frame(self.root,padding=18)
        shell.pack(fill="both",expand=True)
        self.hero = tk.Canvas(shell,height=108,borderwidth=0,highlightthickness=0)
        self.hero.pack(fill="x",pady=(0,12))
        self.hero.bind("<Configure>",lambda _:self.paint_hero())
        bar = ttk.Frame(shell)
        bar.pack(fill="x",pady=(0,8))
        ttk.Label(bar,text="Installation").pack(side="left",padx=(0,8))
        profile = ttk.Combobox(bar,textvariable=self.profile,values=PROFILES,state="readonly",width=14)
        profile.pack(side="left")
        profile.bind("<<ComboboxSelected>>",self.switch)
        theme = ttk.Combobox(bar,textvariable=self.theme,values=tuple(PALETTES),state="readonly",width=8)
        theme.pack(side="right")
        theme.bind("<<ComboboxSelected>>",self.change_theme)
        self.overview = tk.StringVar(value="No managed bridge running")
        ttk.Label(shell,textvariable=self.overview,style="Status.TLabel",wraplength=665).pack(fill="x",pady=(0,8))
        buttons = ttk.Frame(shell)
        buttons.pack(fill="x")
        self.start_button = ttk.Button(buttons,text="Start",command=self.start,style="Primary.TButton")
        self.stop_button = ttk.Button(buttons,text="Stop",command=lambda:self.stop(False))
        self.restart_button = ttk.Button(buttons,text="Restart",command=self.restart_bridge)
        for button in (self.start_button,self.stop_button,self.restart_button):
            button.pack(side="left",padx=(0,6))
        self.health_button = ttk.Button(buttons,text="Check Health",command=self.open_health)
        self.health_button.pack(side="left",padx=(0,6))
        if FROZEN and sys.platform == "win32":
            ttk.Button(buttons,text="Create desktop shortcut",command=self.shortcut).pack(side="right")
        self.tabs = ttk.Notebook(shell)
        self.tabs.pack(fill="both",expand=True,pady=(12,0))
        console = ttk.Frame(self.tabs,padding=10)
        config = ttk.Frame(self.tabs,padding=14)
        services = ttk.Frame(self.tabs,padding=14)
        self.services_page = services
        maintain = ttk.Frame(self.tabs,padding=14)
        for page,label in ((console,"Live console"),(services,"Services"),(config,"Profiles"),(maintain,"Backups & updates")):
            self.tabs.add(page,text=label)
        tools = ttk.Frame(console)
        tools.pack(fill="x",pady=(0,6))
        self.search = tk.StringVar()
        search = ttk.Entry(tools,textvariable=self.search)
        search.pack(side="left",fill="x",expand=True,padx=(0,4))
        search.bind("<Return>",lambda _:self.find())
        for label,action in (("Find next",self.find),("Copy",self.copy),("Clear",self.clear),
                             ("Export log",self.export_log)):
            ttk.Button(tools,text=label,command=action).pack(side="left",padx=2)
        text_area = ttk.Frame(console)
        text_area.pack(fill="both",expand=True)
        scroll = ttk.Scrollbar(text_area)
        scroll.pack(side="right",fill="y")
        self.console = tk.Text(text_area,wrap="word",state="disabled",font=("Consolas",10),
                               yscrollcommand=scroll.set,padx=10,pady=8,relief="flat")
        self.console.pack(side="left",fill="both",expand=True)
        scroll.configure(command=self.console.yview)
        config.columnconfigure(1,weight=1)
        for row,key in enumerate(PATH_KEYS):
            ttk.Label(config,text=LABELS[key]).grid(row=row,column=0,sticky="w",padx=(0,12),pady=4)
            ttk.Entry(config,textvariable=self.entries[key]).grid(row=row,column=1,sticky="ew",pady=4)
            ttk.Button(config,text="Browse…",command=lambda key=key:self.browse(key)).grid(row=row,column=2,padx=(8,0))
        model_row = len(PATH_KEYS)
        ttk.Label(config,text="Embedding model").grid(row=model_row,column=0,sticky="w",padx=(0,12),pady=4)
        self.model_picker = ttk.Combobox(config,textvariable=self.embedding_model,state="readonly")
        self.model_picker.grid(row=model_row,column=1,sticky="ew",pady=4)
        self.model_picker.bind("<<ComboboxSelected>>",lambda _:self.update_model_picker())
        self.model_refresh = ttk.Button(config,text="Refresh models",command=self.refresh_models)
        self.model_refresh.grid(row=model_row,column=2,padx=(8,0))
        ttk.Label(config,textvariable=self.model_status,wraplength=550).grid(row=model_row+1,column=1,sticky="w")
        self.tabs.bind("<<NotebookTabChanged>>",
                       lambda _:self.refresh_models() if self.tabs.select()==str(config) and self.model_catalog is None else None)
        ttk.Button(config,text="Save profile",command=self.save,style="Primary.TButton").grid(
            row=model_row+2,column=1,sticky="e",pady=12)
        self.services = {}
        ttk.Checkbutton(services,text="Check health every 30 seconds",variable=self.periodic_health,
                        command=self.toggle_periodic_health).grid(row=0,column=0,columnspan=2,sticky="w",pady=(0,12))
        for row,name in enumerate(("Bridge","Ollama","ComfyUI","SQLite","LanceDB","Memory retrieval"),start=1):
            ttk.Label(services,text=name,style="Status.TLabel").grid(row=row,column=0,sticky="w",pady=8,padx=(0,24))
            self.services[name] = tk.StringVar(value="Not checked yet")
            ttk.Label(services,textvariable=self.services[name],wraplength=510).grid(row=row,column=1,sticky="w")
        self.update_button = ttk.Button(maintain,text="Update Test Installation",command=self.update,style="Primary.TButton")
        self.update_button.pack(anchor="w",pady=(0,8))
        self.checkout_label = tk.StringVar(value=str(self.checkout or "No source checkout selected"))
        ttk.Button(maintain,text="Choose update source…",command=self.choose_checkout).pack(anchor="w")
        ttk.Label(maintain,textvariable=self.checkout_label,wraplength=620).pack(anchor="w",pady=(2,8))
        for label,command in (("Back up campaign",self.backup),("Recover campaign to a new file",self.recover),
                              ("Restore Smoke-test code backup",self.restore),("Export diagnostics",self.export_diagnostics)):
            ttk.Button(maintain,text=label,command=command).pack(anchor="w",pady=4)
        ttk.Label(maintain,text="Code updates are limited to the configured isolated Smoke-test root.",
                  wraplength=600).pack(anchor="w",pady=14)

    def apply_theme(self):
        bg,panel,ink,muted,accent,button,log,trim = PALETTES[self.theme.get()]
        self.root.configure(bg=bg)
        self.style.configure(".",font=("Segoe UI",10),background=bg,foreground=ink)
        self.style.configure("TNotebook.Tab",padding=(12,8),background=trim)
        self.style.map("TNotebook.Tab",background=[("selected",panel)])
        self.style.configure("TButton",background=trim,padding=(11,6),borderwidth=0)
        self.style.configure("Primary.TButton",background=button,foreground="#ffffff")
        self.style.map("Primary.TButton",background=[("disabled",trim),("active","#a63773")],
                       foreground=[("disabled",muted),("active","#ffffff")])
        self.style.configure("Status.TLabel",font=("Segoe UI Semibold",11))
        self.style.configure("TEntry",fieldbackground=panel)
        self.style.configure("TCombobox",fieldbackground=panel)
        self.console.configure(bg=log,fg="#fff2f9",selectbackground="#8a426d")
        for tag,color in {"info":"#f6a8d1","warning":"#ffd68a","error":"#ff9aaa","success":"#a8e7c2","match":"#4d2245"}.items():
            self.console.tag_configure(tag,background=color if tag == "match" else log,
                                       foreground="#fff" if tag == "match" else color)
        self.paint_hero()

    def paint_hero(self):
        canvas = self.hero
        canvas.delete("all")
        width = max(canvas.winfo_width(),450)
        canvas.configure(bg=PALETTES[self.theme.get()][0])
        for inset,top,bottom,color in ((0,0,108,"#e5a1c9"),(2,2,106,"#512043"),(3,3,104,"#64234e")):
            radius = 22
            left,right = inset,width-inset
            points = [left+radius,top,right-radius,top,right,top,right,top+radius,right,bottom-radius,
                      right,bottom,right-radius,bottom,left+radius,bottom,left,bottom,left,bottom-radius,
                      left,top+radius,left,top]
            canvas.create_polygon(points,smooth=True,splinesteps=24,fill=color)
        canvas.create_image(51,54,image=self.hero_logo)
        canvas.create_text(99,40,text="Circe GM",anchor="w",fill="#fff2fa",font=("Georgia",25,"bold"))
        canvas.create_text(102,76,text="Control Panel",anchor="w",fill="#ffc9e7",font=("Segoe UI Semibold",12))
        canvas.create_arc(width-260,27,width-34,86,start=20,extent=164,style="arc",outline="#a45686",width=2)
        canvas.create_arc(width-226,43,width-54,83,start=172,extent=182,style="arc",outline="#a45686",width=2)
        for offset,y,size in ((40,25,14),(83,78,12),(143,53,22),(196,30,11),(230,72,10)):
            canvas.create_text(width-offset,y,text="✦",fill="#ffc1df",font=("Segoe UI Symbol",size))
        canvas.create_text(width-90,43,text="♥",fill="#f38dbd",font=("Segoe UI Symbol",24))

    def save_preferences(self):
        try:
            self.storage.mkdir(parents=True,exist_ok=True)
            saved = {"theme":self.theme.get(),"checkout":str(self.checkout or ""),
                     "periodic_health":self.periodic_health.get()}
            atomic_write(self.preferences,json.dumps(saved,indent=2).encode("utf-8"))
        except OSError as error:
            self.log("error",f"Could not save panel preferences. {error}")

    def change_theme(self,_event):
        self.apply_theme()
        self.save_preferences()

    def choose_checkout(self):
        folder = filedialog.askdirectory(title="Choose the Circe source checkout")
        if folder:
            checkout = Path(folder).resolve()
            if not is_checkout(checkout):
                messagebox.showerror("Invalid update source","Choose the Circe source folder containing Python and Foundry.")
                return
            self.checkout = checkout
            self.checkout_label.set(str(checkout))
            self.save_preferences()

    def shortcut(self):
        try:
            create_shortcut(Path(sys.executable).resolve())
        except (OSError,subprocess.TimeoutExpired) as error:
            messagebox.showerror("Desktop shortcut",str(error))
        else:
            messagebox.showinfo("Desktop shortcut","The Circe Control Panel shortcut is on your desktop.")

    def emit(self, level, text):
        self.events.put((level,text))

    def log(self, level, text):
        if level == "log":
            level = ("error" if re.search(r"error|failed|traceback|exception",text,re.I) else
                     "warning" if re.search(r"warn|retry|unavailable",text,re.I) else
                     "success" if re.search(r"ready|verified|persisted|recorded",text,re.I) else "")
        self.console.configure(state="normal")
        at_end = self.console.yview()[1] > .98
        self.console.insert("end",datetime.now().strftime("%H:%M:%S") + "  " + text + "\n",level)
        if int(self.console.index("end-1c").split(".")[0]) > 8000:
            self.console.delete("1.0","1001.0")
        if at_end:
            self.console.see("end")
        self.console.configure(state="disabled")

    def pump(self):
        try:
            while True:
                event,value = self.events.get_nowait()
                if event == "health":
                    profile,campaign,generation,stamp,results,error = value
                    self.checking = False
                    if error:
                        self.log("error",f"Health check failed. {error}")
                    if self.profiles[profile]["campaign"] == campaign:
                        if generation != self.bridge_generation:
                            results.pop("Bridge",None)
                            results.pop("LanceDB",None)
                            results.pop("Memory retrieval",None)
                        self.record_health(profile,stamp,results)
                elif event == "embedding-models":
                    models,error = value
                    self.loading_models = False
                    self.model_refresh.configure(state="normal")
                    if error:
                        self.model_status.set(f"Could not discover Ollama embedding models. {error}")
                    else:
                        self.model_catalog = models
                        self.update_model_picker()
                elif event == "startup-health":
                    process,stamp,result = value
                    if self.startup_pending(process):
                        self.record_health(self.current,stamp,{"Bridge":result})
                        self.bridge.observe(result[1])
                        if self.bridge.ready:
                            self.managed_version = result[0]
                            self.bridge_generation += 1
                        else:
                            self.root.after(750,lambda process=process:self.check_startup(process))
                elif event == "launch":
                    self.launching = False
                    if value:
                        self.log("error",value)
                    elif not self.closing:
                        self.check_startup(self.bridge.process)
                    if self.closing:
                        if self.bridge.running():
                            self.stop(False)
                        elif not self.working:
                            self.finish()
                            return
                elif event == "exit":
                    pid,code = value
                    if self.bridge.process.pid != pid:
                        continue
                    self.bridge_generation += 1
                    expected = self.bridge.stopping
                    before_ready = " before it became ready" if not self.bridge.ready and not expected else ""
                    reason = f"Bridge PID {pid} {'stopped' if expected else 'exited unexpectedly'}{before_ready} (exit code {code})."
                    self.bridge_exit = reason
                    self.log("success" if expected and code == 0 else "error",reason)
                    if self.closing:
                        self.finish()
                        return
                    if self.restart:
                        self.restart = False
                        self.start()
                elif event == "job":
                    self.working = False
                    self.log(*value)
                    if self.closing and not self.bridge.running():
                        self.finish()
                        return
                else:
                    self.log(event,value)
        except Empty:
            pass
        managed = self.bridge.running()
        self.overview.set("Stopping safely…" if managed and self.bridge.stopping else
                          f"Managed bridge • v{self.managed_version} • PID {self.bridge.process.pid}"
                          if managed and self.bridge.ready else
                          "Bridge still starting • see the console" if managed and self.bridge.delayed else
                          "Starting bridge…" if managed or self.launching else
                          self.bridge_exit or "No managed bridge running")
        self.start_button.configure(state="disabled" if managed or self.launching or self.working else "normal")
        self.health_button.configure(state="disabled" if self.checking else "normal",
                                     text="Checking…" if self.checking else "Check Health")
        for button in (self.stop_button,self.restart_button):
            button.configure(state="normal" if managed and not self.launching and not self.bridge.stopping else "disabled")
        self.update_button.configure(state="normal" if self.current == "Smoke-test" and not managed
                                     and not self.launching and not self.working else "disabled")
        self.root.after(120,self.pump)

    def record_health(self, profile, stamp, results):
        self.health[profile].update({name:(stamp,state,detail) for name,(state,detail) in results.items()})
        if profile == self.current:
            self.show_health()

    def show_health(self):
        for name,label in self.services.items():
            record = self.health[self.current].get(name)
            if record is None:
                label.set("Not checked yet")
                continue
            stamp,state,detail = record
            if name == "Bridge" and isinstance(detail,dict):
                owner = "Managed" if self.bridge.process and detail["pid"] == self.bridge.process.pid else "External"
                state = f"{owner} bridge • v{state} • PID {detail['pid']}"
            if isinstance(detail,str):
                state = f"{state}. {detail}"
            label.set(f"{state}\nLast checked {stamp}")

    def open_health(self):
        self.tabs.select(self.services_page)
        self.check_health()

    def check_health(self):
        if self.checking or self.closing:
            return
        self.checking = True
        name = self.current
        path = self.profiles[name]["campaign"]
        generation = self.bridge_generation
        def check():
            try:
                results = service_status(Path(path).expanduser().resolve() if path else None)
            except Exception as error:
                self.emit("health",(name,path,generation,"",{},str(error)))
            else:
                self.emit("health",(name,path,generation,self.health_timestamp(),results,None))
        self.pool.submit(check)

    @staticmethod
    def health_timestamp():
        return datetime.now().astimezone().isoformat(sep=" ",timespec="seconds")

    def schedule_health(self):
        if self.periodic_health.get() and not self.closing:
            self.health_timer = self.root.after(30000,self.periodic_check)

    def periodic_check(self):
        self.health_timer = None
        if not self.launching and not self.startup_pending(self.bridge.process):
            self.check_health()
        self.schedule_health()

    def toggle_periodic_health(self):
        if self.health_timer is not None:
            self.root.after_cancel(self.health_timer)
            self.health_timer = None
        self.schedule_health()
        self.save_preferences()

    def startup_pending(self, process):
        return (process is self.bridge.process and self.bridge.running()
                and not (self.bridge.ready or self.bridge.stopping or self.closing))

    def check_startup(self, process):
        if not self.startup_pending(process):
            return
        def check():
            try:
                result = bridge_status()
            except Exception as error:
                result = ("Check failed",str(error))
            self.emit("startup-health",(process,self.health_timestamp(),result))
        self.pool.submit(check)

    def load_fields(self):
        for key in PATH_KEYS:
            self.entries[key].set(self.profiles[self.current][key])
        self.embedding_model.set(self.profiles[self.current].get("embedding_model",EMBEDDING_INHERIT))
        self.update_model_picker()

    def update_model_picker(self):
        selected = self.embedding_model.get()
        defaults = [EMBEDDING_INHERIT,EMBEDDING_DISABLED]
        available = defaults + (self.model_catalog or [])
        if selected not in available:
            available.append(selected)
        self.model_picker.configure(values=available)
        if self.model_catalog is None or self.loading_models:
            return
        if selected not in defaults and selected not in self.model_catalog:
            self.model_status.set(f"Saved model {selected} is unavailable. Refresh or choose another model.")
        elif not self.model_catalog:
            self.model_status.set("No compatible local embedding models found.")
        else:
            self.model_status.set("Applies the next time this profile starts.")

    def refresh_models(self):
        if self.loading_models or self.closing:
            return
        self.loading_models = True
        self.model_refresh.configure(state="disabled")
        self.model_status.set("Checking installed Ollama models…")
        def finish(task):
            try:
                self.emit("embedding-models",(task.result(),None))
            except Exception as error:
                self.emit("embedding-models",(None,str(error)))
        self.pool.submit(EMBEDDING_MODELS.embedding_catalog).add_done_callback(finish)

    def switch(self,_event):
        if self.launching or self.bridge.running() or self.working:
            self.profile.set(self.current)
            self.log("warning","Stop the managed bridge and finish maintenance before switching profiles.")
            return
        self.current = self.profile.get()
        self.load_fields()
        self.show_health()

    def browse(self,key):
        picker = filedialog.askopenfilename if key == "interpreter" else filedialog.askdirectory
        if value := picker(title=LABELS[key]):
            self.entries[key].set(value)

    def save(self):
        profiles = {**self.profiles,self.current:{key:entry.get().strip() for key,entry in self.entries.items()}}
        if (model := self.embedding_model.get()) != EMBEDDING_INHERIT:
            profiles[self.current]["embedding_model"] = model
        try:
            paths_for(profiles,self.current)
            if profiles != self.profiles or not self.file.is_file():
                save_profiles(self.file,profiles)
            if profiles[self.current]["campaign"] != self.profiles[self.current]["campaign"]:
                self.health[self.current].pop("SQLite",None)
                self.show_health()
            self.profiles = profiles
            self.log("success",f"Saved the {self.current} profile.")
            return True
        except (OSError,ValueError) as error:
            self.log("error",str(error))
            return False

    def start(self):
        if self.launching or self.bridge.running() or self.working:
            return
        if not self.save():
            return
        self.bridge_generation += 1
        self.managed_version = ""
        self.bridge_exit = ""
        self.launching = True
        future = self.pool.submit(self.bridge.start,self.profiles,self.current)
        def result(task):
            try:
                task.result()
            except Exception as error:
                self.emit("launch",str(error))
            else:
                self.emit("launch",None)
        future.add_done_callback(result)

    def restart_bridge(self):
        if self.bridge.running():
            self.stop(True)

    def stop(self,restart):
        try:
            self.restart = restart
            self.bridge.stop()
        except OSError as error:
            self.restart = False
            self.log("error",str(error))

    def execute(self,action):
        if self.working:
            self.log("warning","Wait for the current maintenance operation.")
            return
        self.working = True
        def finish(task):
            try:
                self.emit("job",("success",str(task.result())))
            except Exception as error:
                self.emit("job",("error",str(error)))
        self.pool.submit(action).add_done_callback(finish)

    def update(self):
        if self.checkout is None or not is_checkout(self.checkout):
            messagebox.showerror("Update Smoke-test","Choose a Circe source checkout before updating.")
            return
        if not self.save() or not messagebox.askyesno("Update Smoke-test",
                "Close the isolated Foundry world. Back up Smoke-test, install the update and verify bridge startup?"):
            return
        profiles = self.profiles
        source = self.checkout
        def update():
            folder = self.storage/"backups"
            folder.mkdir(parents=True,exist_ok=True)
            self.emit("info","Validating the Smoke-test update. The panel will test startup with disposable data.")
            return f"Smoke-test updated and startup verified. Code backup: {update_installation(profiles,folder,source=source)}"
        self.execute(update)

    def restore(self):
        if self.current != "Smoke-test" or self.bridge.running():
            self.log("warning","Stop the managed bridge and select Smoke-test before restoring code.")
            return
        if not self.save():
            return
        folder = filedialog.askdirectory(title="Select a Smoke-test backup folder")
        if folder and messagebox.askyesno("Restore Smoke-test code","Replace the selected installation's code with this backup?"):
            profiles = self.profiles
            source = self.checkout
            def restore():
                restore_installation(profiles,Path(folder),source=source)
                return "Smoke-test code restored."
            self.execute(restore)

    def backup(self):
        if not self.save():
            return
        campaign = self.profiles[self.current]["campaign"]
        if not campaign:
            self.log("error","Configure a campaign data folder.")
            return
        destination = filedialog.asksaveasfilename(title="Save a standalone SQLite backup",defaultextension=".sqlite3")
        if destination:
            self.execute(lambda:f"Verified SQLite backup of {copy_database(Path(campaign)/'circe-campaign.sqlite3',Path(destination))} exchanges.")

    def recover(self):
        source = filedialog.askopenfilename(title="Choose a verified SQLite snapshot",filetypes=[("SQLite","*.sqlite3")])
        if source:
            target = filedialog.asksaveasfilename(title="Recover to a new SQLite file",defaultextension=".sqlite3")
            if target:
                self.execute(lambda:f"Recovered {copy_database(Path(source),Path(target),standalone=True)} exchanges to {target}.")

    def find(self):
        self.console.tag_remove("match","1.0","end")
        term = self.search.get()
        if term:
            start = (self.console.search(term,"insert +1c",stopindex="end",nocase=True)
                     or self.console.search(term,"1.0",stopindex="end",nocase=True))
            if start:
                self.console.tag_add("match",start,start+f" +{len(term)}c")
                self.console.mark_set("insert",start)
                self.console.see(start)

    def copy(self):
        text = self.console.get("sel.first","sel.last") if self.console.tag_ranges("sel") else self.console.get("1.0","end-1c")
        self.root.clipboard_clear()
        self.root.clipboard_append(text)

    def clear(self):
        self.console.configure(state="normal")
        self.console.delete("1.0","end")
        self.console.configure(state="disabled")

    def export_log(self):
        self.write_export(self.console.get("1.0","end-1c"),".log")

    def export_diagnostics(self):
        if messagebox.askyesno("Export diagnostics","Bridge logs can include private campaign material. Save a local diagnostic file?"):
            self.write_export(json.dumps({"profile":self.current,"services":self.health[self.current],
                "console":self.console.get("1.0","end-1c")},indent=2,ensure_ascii=False),".json")

    def write_export(self,text,suffix):
        if path := filedialog.asksaveasfilename(defaultextension=suffix):
            try:
                Path(path).write_text(text,encoding="utf-8")
            except OSError as error:
                self.log("error",str(error))

    def close(self):
        if self.launching or self.bridge.running() or self.working:
            self.closing = True
            self.stop(False)
        else:
            self.finish()

    def finish(self):
        self.pool.shutdown(wait=False,cancel_futures=True)
        self.root.destroy()


if __name__ == "__main__":
    try:
        root = tk.Tk()
    except tk.TclError as error:
        if sys.platform == "win32":
            import ctypes
            ctypes.windll.user32.MessageBoxW(None,
                f"Circe needs Python with working Tcl/Tk support. Repair the Python installation and enable Tcl/Tk.\n\n{error}",
                "Circe Control Panel",0x10)
        else:
            print(f"Circe Control Panel could not start Tcl/Tk: {error}",file=sys.stderr)
        raise SystemExit(1)
    Panel(root)
    root.mainloop()
