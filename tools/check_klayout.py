# KLayout reads ptm22's layer properties and tech LEF. Run:
#   klayout -b -r tools/check_klayout.py   (from the repository's top folder)
import pya, os, shutil, tempfile
root = os.getcwd()
view = pya.LayoutView()
view.load_layer_props(os.path.join(root, "libs.tech/klayout/ptm22.lyp"))
names = []
it = view.begin_layers()
while not it.at_end():
    names.append(it.current().name)
    it.next()
print(f"lyp: {len(names)} layers, first {names[0]!r}, last {names[-1]!r}")
layout = pya.Layout()
options = pya.LoadLayoutOptions()
config = options.lefdef_config
config.map_file = os.path.join(root, "libs.tech/klayout/ptm22.map")
# KLayout knows LEF by its extension: a copy named .lef.
copy = os.path.join(tempfile.mkdtemp(), "ptm22.lef")
shutil.copy(os.path.join(root, "libs.ref/ptm22_sc/techlef/ptm22_sc__nom.tlef"), copy)
layout.read(copy, options)
print(f"tech LEF read: dbu {layout.dbu}, {layout.layers()} layers, {layout.cells()} cells")
