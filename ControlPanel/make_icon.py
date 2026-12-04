# SPDX-License-Identifier: AGPL-3.0-only
"""Rebuild Circe's original app icon from its drawn shapes using Pillow."""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter


SIZE = 256
SCALE = 3
ASSETS = Path(__file__).with_name("assets")


def points(vertices):
    return [(round(x*SCALE),round(y*SCALE)) for x,y in vertices]


def heart():
    start = (128,191)
    segments = (
        ((117,182),(64,153),(61,115)),
        ((57,77),(105,64),(128,95)),
        ((151,64),(199,77),(195,115)),
        ((192,153),(139,182),(128,191)),
    )
    shape = [start]
    for first,second,end in segments:
        for step in range(1,33):
            t = step/32
            u = 1-t
            shape.append(tuple(u**3*a+3*u*u*t*b+3*u*t*t*c+t**3*d
                               for a,b,c,d in zip(start,first,second,end)))
        start = end
    return points(shape)


def sparkle(draw, x, y, radius, color):
    offsets = [(0,-1),(.2,-.25),(.72,0),(.2,.25),(0,1),(-.2,.25),(-.72,0),(-.2,-.25)]
    draw.polygon(points([(x+dx*radius,y+dy*radius) for dx,dy in offsets]),fill=color)


def main():
    image = Image.new("RGBA",(SIZE*SCALE,)*2)
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((13*SCALE,13*SCALE,243*SCALE,243*SCALE),radius=56*SCALE,
                           fill="#512042",outline="#d374a8",width=4*SCALE)
    draw.rounded_rectangle((22*SCALE,22*SCALE,234*SCALE,234*SCALE),radius=50*SCALE,
                           outline="#a94b83",width=2*SCALE)
    glow = Image.new("RGBA",image.size)
    ImageDraw.Draw(glow).ellipse((43*SCALE,55*SCALE,210*SCALE,204*SCALE),fill="#c25192")
    image.alpha_composite(glow.filter(ImageFilter.GaussianBlur(20*SCALE)))
    draw = ImageDraw.Draw(image)
    draw.polygon(points([(108,166),(66,212),(99,204),(106,221),(139,180)]),fill="#cf659f")
    draw.polygon(points([(144,166),(189,211),(158,204),(150,221),(115,179)]),fill="#cf659f")
    shape = heart()
    mask = Image.new("L",image.size)
    ImageDraw.Draw(mask).polygon(shape,fill=255)
    gradient = Image.new("RGBA",image.size)
    fill = ImageDraw.Draw(gradient)
    for y in range(72*SCALE,193*SCALE):
        blend = (y/SCALE-72)/121
        shade = tuple(round(light+(dark-light)*blend) for light,dark in zip((255,193,221),(221,66,141)))
        fill.line((58*SCALE,y,198*SCALE,y),fill=shade)
    image.paste(gradient,(0,0),mask)
    draw.line(shape,fill="#ffe2f2",width=4*SCALE)
    sparkle(draw,121,128,26,"#fff4cd")
    sparkle(draw,188,57,25,"#fff4cd")
    sparkle(draw,61,73,16,"#ffcfeb")
    sparkle(draw,203,159,15,"#ffcfeb")
    sparkle(draw,47,153,13,"#fff4cd")
    sparkle(draw,143,148,8,"#fff4cd")
    ASSETS.mkdir(exist_ok=True)
    image = image.resize((SIZE,SIZE),Image.Resampling.LANCZOS)
    image.save(ASSETS/"circe.png")
    image.save(ASSETS/"circe.ico",sizes=[(size,size) for size in (16,24,32,48,64,128,256)])


if __name__ == "__main__":
    main()
