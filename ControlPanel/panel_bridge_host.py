# SPDX-License-Identifier: AGPL-3.0-only
"""Run older Circe bridges with the panel's stdin shutdown protocol."""
import importlib.util
from pathlib import Path
import sys
import threading


def main(script):
    sys.path.insert(0,str(script.parent))
    spec = importlib.util.spec_from_file_location("circe_bridge",script)
    bridge = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = bridge
    spec.loader.exec_module(bridge)

    class ManagedServer(bridge.BridgeServer):
        def serve_forever(self):
            def wait_for_stop():
                for command in sys.stdin:
                    if command.strip() == "shutdown":
                        break
                print("Stopping after the active request and queued memory writes.",flush=True)
                self.shutdown()

            threading.Thread(target=wait_for_stop,daemon=True,name="circe-panel").start()
            try:
                super().serve_forever()
            finally:
                with self.command_lock:
                    memory = bridge.MEMORY
                    if memory is not None:
                        memory.worker.shutdown(wait=True)
                        index = getattr(getattr(memory,"event_search",None),"lance",None)
                        if index:
                            index.jobs.shutdown(wait=True)

    bridge.BridgeServer = ManagedServer
    bridge.main()


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())
