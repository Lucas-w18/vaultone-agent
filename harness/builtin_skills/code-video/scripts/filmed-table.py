"""A pocket watch on a table by the window, 6 s: scanned things, sun through leaves, a hand-held camera that comes closer. Rewrite it for your own subject."""
import math

from filmed import FILM, bpy, camera, dust, film, place, room, sun, surface, window

film(6, samples=160, look={"contrast": 1.3, "exposure": -0.2})
room("lythwood_room", turn=279, strength=0.6)                     # a real room around it: its window is behind the cup and in every reflection
table = bpy.data.objects.new("table", bpy.data.meshes.new("table"))
table.data.from_pydata([(-0.55, -0.35, 0), (0.55, -0.35, 0), (0.55, 0.62, 0), (-0.55, 0.62, 0)], [], [(0, 1, 2, 3)])
table.data.materials.append(surface("wood_table_worn", 0.55, bump=0.00012, dirt=0.10, shine=0.2, relief=0.5))
bpy.context.scene.collection.objects.link(table)
dust((0, 0, 0), 0.16, 1500)
place("tea_set_01", (-0.10, 0.33, 0), only=["saucer_circular_04"])
place("tea_set_01", (-0.096, 0.328, 0.0045), turn=205, only=["cup_small_01"])
watch = place("pocket_watch", (0, 0, 0.0085))
watch.rotation_euler = (math.radians(-90), 0, math.radians(24))  # lying on its back
window(sun(27, -32, strength=8, warm=0.55))
hand = next(o for o in watch.children if "secondes" in o.name)
for f in range(FILM["fps"] * 6 + 1):                              # a fifth of a second at a time, like the real one
    hand.rotation_mode = "XYZ"
    hand.rotation_euler.y = math.radians(6 * math.floor(f / FILM["fps"] * 5) / 5)
    hand.keyframe_insert("rotation_euler", index=1, frame=f)
camera([(0, (0.05, -0.30, 0.10)), (6, (0.01, -0.21, 0.17))], [(0, (0, 0.02, 0.02)), (6, (0, 0.002, 0.004))], lens=62, fstop=9,
       focus=[(0, (-0.09, 0.30, 0.03)), (0.9, (-0.09, 0.30, 0.03)), (1.7, (0, -0.012, 0.01)), (2.1, (0, 0, 0.012)), (6, (0, 0, 0.014))])
