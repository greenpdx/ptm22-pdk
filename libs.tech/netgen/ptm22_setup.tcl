# ptm22's Netgen setup, for LVS. Made by tools/make.py.
permute default
property default
property parallel none
set cells1 [cells list -all -circuit1]
set cells2 [cells list -all -circuit2]

# Transistors: source and drain swap; fingers side by side are one.
foreach dev {ptm22_nfet ptm22_pfet ptm22_nfet_lp ptm22_pfet_lp} {
    foreach c {1 2} {
        if {[lsearch [set cells$c] $dev] >= 0} {
            permute "-circuit$c $dev" 1 3
            property "-circuit$c $dev" parallel enable
            property "-circuit$c $dev" parallel {l critical}
            property "-circuit$c $dev" parallel {w add}
            property "-circuit$c $dev" tolerance {l 0.01} {w 0.01}
            property "-circuit$c $dev" delete mult
        }
    }
}

# Fills, the tap and decaps only join the rails: not compared.
foreach c {1 2} {
    foreach cell [set cells$c] {
        if {[regexp {^ptm22_sc__(fill|tapvpwrvgnd|decap)_[0-9]+$} $cell]} {
            ignore class "-circuit$c $cell"
        }
    }
}

# A cell black-boxed in LVS: its pins matched by name.
if {[model blackbox]} {
    foreach cell $cells1 {
        if {[model "-circuit1 $cell"] == "blackbox" && [lsearch $cells2 $cell] >= 0} {
            equate pins "-circuit1 $cell" "-circuit2 $cell"
        }
    }
}
