# Standalone upstream-shell experiment. Run from this repository's root.
analyze -sv12 docs/example/fsm.sv
elaborate -top fsm -disable_auto_bbox
clock clk
reset -none
set_engines informal-bmc informal-kind informal-ic3
set_prove_cache off
puts "INVENTORY [get_property_list]"
puts "ASSUMPTIONS [get_property_list -include {type assume}]"
prove -all -time_limit 5s -total_time_limit 30s
report -detail
