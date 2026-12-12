from PIL import Image, ImageDraw
S = 1024
im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
d = ImageDraw.Draw(im)
c = S // 2
r = int(S * 0.47)
d.polygon([(c, c - r), (c + r, c), (c, c + r), (c - r, c)], fill=(14, 124, 134, 255))       # teal diamond
w = (232, 232, 232, 255)                                                                      # silver
d.rectangle([c - 55, c - 250, c + 55, c + 40], fill=w)                                       # arrow shaft
d.polygon([(c - 170, c + 10), (c + 170, c + 10), (c, c + 190)], fill=w)                      # arrow head
d.rectangle([c - 175, c + 225, c + 175, c + 280], fill=w)                                    # tray
import os
base = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src", "uitlms", "assets", "app_icon")
im.resize((256, 256), Image.LANCZOS).save(base + ".png")
im.resize((256, 256), Image.LANCZOS).save(base + ".ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
print("ok")
