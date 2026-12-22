/* Continuous Printing - Magnetic Grip v0.2
   Units: mm. Default assembly view: magnets and grip face DOWN.
   Set orientation="print" before exporting STL (flat face on bed).
   Install magnets after printing, with suitable heat-resistant adhesive.
   F6 render, then File > Export > Export as STL.
*/
/* [Layout] */
orientation = "installed"; // [installed:Magnets down, print:Ready for slicing]
variant = "B"; // [all:A+B+C, A:Rounded ribs, B:Rounded serrations, C:Rounded nubs]
size = "mini"; // [short:80 mm, long:175 mm, custom:Custom]
custom_length = 80;
bar_width = 12;
body_height = 4;
corner_radius = 1.5;
layout_gap = 8;
/* [Magnets] */
magnet_diameter = 3.98;
magnet_thickness = 2.92;
custom_magnet_count = 3;
magnet_end_margin = 8;
diameter_clearance = 0.20; // total diameter allowance
face_recess = 0.05; // magnet face recessed inside pocket, relative to body contact face
adhesive_allowance = 0.10;
/* [Grip] */
rib_height = 0.25;
serration_height = 0.30;
nub_height = 0.30;
/* [Hidden] */
bar_length = size=="mini"? 40 : size == "short" ? 80 : size=="long" ? 175 : custom_length;
magnet_count = size=="short" ? 6 : size=="long" ? 14 : custom_magnet_count;
$fn = 40;
eps = 0.02;
pocket_d = magnet_diameter + diameter_clearance;
pocket_depth = magnet_thickness + face_recess + adhesive_allowance;
rail_y = bar_width/2 - 2;
assert(bar_length > 2*magnet_end_margin);
assert(magnet_count >= 1 && floor(magnet_count)==magnet_count);
assert(body_height-pocket_depth >= 0.8, "Insufficient pocket floor");
assert(rail_y - 0.7 > pocket_d/2, "Grip rows intersect magnet pockets");
assert(magnet_end_margin > pocket_d/2+1);
assert(magnet_count==1 || (bar_length-2*magnet_end_margin)/max(1,magnet_count-1)>pocket_d+1);
assert(corner_radius > 0 && corner_radius < min(bar_length,bar_width)/2);
module body(){
  linear_extrude(body_height)
    offset(r=corner_radius) square([bar_length-2*corner_radius,bar_width-2*corner_radius],center=true);
}
module pockets(){
  for(i=[0:magnet_count-1]){
    x=magnet_count==1?0:-bar_length/2+magnet_end_margin+i*(bar_length-2*magnet_end_margin)/(magnet_count-1);
    translate([x,0,body_height-pocket_depth]) cylinder(h=pocket_depth+eps,d=pocket_d);
  }
}
// Rounded capsule embedded in the body. Flat print face remains at Z=0.
module capsule(x1,x2,y,h,r){
  hull() for(x=[x1,x2]) translate([x,y,body_height+h-r]) sphere(r=r,$fn=12);
}
module grip_A(){
  for(y=[-rail_y,rail_y]) capsule(-bar_length/2+3,bar_length/2-3,y,rib_height,0.35);
}
module grip_B(){
  for(y=[-rail_y,rail_y]) for(x=[-bar_length/2+3:1.6:bar_length/2-3])
    hull() for(dy=[-0.55,0.55])
      translate([x,y+dy,body_height+serration_height-0.35]) sphere(r=0.35,$fn=12);
}
module grip_C(){
  for(y=[-rail_y,rail_y]) for(x=[-bar_length/2+3:2:bar_length/2-3])
    capsule(x,x,y,nub_height,0.5);
}
module print_bar(v){
  difference(){
    union(){body(); if(v=="A") grip_A(); else if(v=="B") grip_B(); else grip_C();}
    pockets();
  }
}
// Installed orientation: teeth touch Z=0; pockets open downward.
module bar(v){
  h = v=="A" ? rib_height : v=="B" ? serration_height : nub_height;
  if(orientation=="print") print_bar(v);
  else translate([0,0,body_height+h]) rotate([180,0,0]) print_bar(v);
}
assert(orientation=="installed" || orientation=="print");
assert(size=="mini" || size=="short" || size=="long" || size=="custom");
if(variant=="all") for(i=[0:2]) translate([0,(i-1)*(bar_width+layout_gap),0]) bar(["A","B","C"][i]);
else {assert(variant=="A" || variant=="B" || variant=="C"); bar(variant);}
