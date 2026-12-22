# Simulation traces

These traces use only the checked-in synthetic fixtures and an isolated fake host.

## 2 segments

```text
02 job_started                   segment=1 phase=- checkpoint=-
03 manufacturing_phase_changed   segment=1 phase=INITIALIZATION checkpoint=-
04 segment_started               segment=1 phase=INITIALIZATION checkpoint=-
05 manufacturing_phase_changed   segment=1 phase=ALIGNMENT checkpoint=-
06 manufacturing_phase_changed   segment=1 phase=BASE_PRINTING checkpoint=-
07 checkpoint_reached            segment=1 phase=BASE_PRINTING checkpoint=insert_1
08 manufacturing_phase_changed   segment=1 phase=MATERIAL_INSERTION checkpoint=insert_1
09 checkpoint_ready              segment=1 phase=MATERIAL_INSERTION checkpoint=insert_1
10 confirmation_received         segment=1 phase=MATERIAL_INSERTION checkpoint=insert_1
11 restoration_started           segment=1 phase=MATERIAL_INSERTION checkpoint=insert_1
12 restoration_planned           segment=1 phase=MATERIAL_INSERTION checkpoint=insert_1
13 restoration_completed         segment=1 phase=MATERIAL_INSERTION checkpoint=insert_1
14 printing_resumed              segment=1 phase=MATERIAL_INSERTION checkpoint=-
15 manufacturing_phase_changed   segment=1 phase=OVERPRINTING checkpoint=-
16 manufacturing_phase_changed   segment=1 phase=FABRIC_REPOSITIONING checkpoint=-
17 checkpoint_reached            segment=1 phase=FABRIC_REPOSITIONING checkpoint=reposition_1
18 checkpoint_ready              segment=1 phase=FABRIC_REPOSITIONING checkpoint=reposition_1
19 confirmation_received         segment=1 phase=FABRIC_REPOSITIONING checkpoint=reposition_1
20 restoration_started           segment=1 phase=FABRIC_REPOSITIONING checkpoint=reposition_1
21 restoration_planned           segment=1 phase=FABRIC_REPOSITIONING checkpoint=reposition_1
22 restoration_completed         segment=1 phase=FABRIC_REPOSITIONING checkpoint=reposition_1
23 printing_resumed              segment=1 phase=FABRIC_REPOSITIONING checkpoint=-
24 segment_completed             segment=1 phase=FABRIC_REPOSITIONING checkpoint=-
25 segment_started               segment=2 phase=FABRIC_REPOSITIONING checkpoint=-
26 manufacturing_phase_changed   segment=2 phase=ALIGNMENT checkpoint=-
27 manufacturing_phase_changed   segment=2 phase=BASE_PRINTING checkpoint=-
28 checkpoint_reached            segment=2 phase=BASE_PRINTING checkpoint=insert_2
29 manufacturing_phase_changed   segment=2 phase=MATERIAL_INSERTION checkpoint=insert_2
30 checkpoint_ready              segment=2 phase=MATERIAL_INSERTION checkpoint=insert_2
31 confirmation_received         segment=2 phase=MATERIAL_INSERTION checkpoint=insert_2
32 restoration_started           segment=2 phase=MATERIAL_INSERTION checkpoint=insert_2
33 restoration_planned           segment=2 phase=MATERIAL_INSERTION checkpoint=insert_2
34 restoration_completed         segment=2 phase=MATERIAL_INSERTION checkpoint=insert_2
35 printing_resumed              segment=2 phase=MATERIAL_INSERTION checkpoint=-
36 manufacturing_phase_changed   segment=2 phase=OVERPRINTING checkpoint=-
37 manufacturing_phase_changed   segment=2 phase=FINALIZATION checkpoint=-
39 segment_completed             segment=2 phase=FINALIZATION checkpoint=-
40 job_completed                 segment=2 phase=FINALIZATION checkpoint=-
```

Restoration is separately authorized while the printing gate remains closed:

```text
insert_1: prior barrier → confirmation → M104 S200 → restoration barrier → resume
reposition_1: prior barrier → confirmation → M104 S200 → restoration barrier → resume
insert_2: prior barrier → confirmation → M104 S200 → restoration barrier → resume
```

## 3 segments

```text
02 job_started                   segment=1 phase=- checkpoint=-
03 manufacturing_phase_changed   segment=1 phase=INITIALIZATION checkpoint=-
04 segment_started               segment=1 phase=INITIALIZATION checkpoint=-
05 manufacturing_phase_changed   segment=1 phase=ALIGNMENT checkpoint=-
06 manufacturing_phase_changed   segment=1 phase=BASE_PRINTING checkpoint=-
07 checkpoint_reached            segment=1 phase=BASE_PRINTING checkpoint=insert_1
08 manufacturing_phase_changed   segment=1 phase=MATERIAL_INSERTION checkpoint=insert_1
09 checkpoint_ready              segment=1 phase=MATERIAL_INSERTION checkpoint=insert_1
10 confirmation_received         segment=1 phase=MATERIAL_INSERTION checkpoint=insert_1
11 restoration_started           segment=1 phase=MATERIAL_INSERTION checkpoint=insert_1
12 restoration_planned           segment=1 phase=MATERIAL_INSERTION checkpoint=insert_1
13 restoration_completed         segment=1 phase=MATERIAL_INSERTION checkpoint=insert_1
14 printing_resumed              segment=1 phase=MATERIAL_INSERTION checkpoint=-
15 manufacturing_phase_changed   segment=1 phase=OVERPRINTING checkpoint=-
16 manufacturing_phase_changed   segment=1 phase=FABRIC_REPOSITIONING checkpoint=-
17 checkpoint_reached            segment=1 phase=FABRIC_REPOSITIONING checkpoint=reposition_1
18 checkpoint_ready              segment=1 phase=FABRIC_REPOSITIONING checkpoint=reposition_1
19 confirmation_received         segment=1 phase=FABRIC_REPOSITIONING checkpoint=reposition_1
20 restoration_started           segment=1 phase=FABRIC_REPOSITIONING checkpoint=reposition_1
21 restoration_planned           segment=1 phase=FABRIC_REPOSITIONING checkpoint=reposition_1
22 restoration_completed         segment=1 phase=FABRIC_REPOSITIONING checkpoint=reposition_1
23 printing_resumed              segment=1 phase=FABRIC_REPOSITIONING checkpoint=-
24 segment_completed             segment=1 phase=FABRIC_REPOSITIONING checkpoint=-
25 segment_started               segment=2 phase=FABRIC_REPOSITIONING checkpoint=-
26 manufacturing_phase_changed   segment=2 phase=ALIGNMENT checkpoint=-
27 manufacturing_phase_changed   segment=2 phase=BASE_PRINTING checkpoint=-
28 checkpoint_reached            segment=2 phase=BASE_PRINTING checkpoint=insert_2
29 manufacturing_phase_changed   segment=2 phase=MATERIAL_INSERTION checkpoint=insert_2
30 checkpoint_ready              segment=2 phase=MATERIAL_INSERTION checkpoint=insert_2
31 confirmation_received         segment=2 phase=MATERIAL_INSERTION checkpoint=insert_2
32 restoration_started           segment=2 phase=MATERIAL_INSERTION checkpoint=insert_2
33 restoration_planned           segment=2 phase=MATERIAL_INSERTION checkpoint=insert_2
34 restoration_completed         segment=2 phase=MATERIAL_INSERTION checkpoint=insert_2
35 printing_resumed              segment=2 phase=MATERIAL_INSERTION checkpoint=-
36 manufacturing_phase_changed   segment=2 phase=OVERPRINTING checkpoint=-
37 manufacturing_phase_changed   segment=2 phase=FABRIC_REPOSITIONING checkpoint=-
38 checkpoint_reached            segment=2 phase=FABRIC_REPOSITIONING checkpoint=reposition_2
39 checkpoint_ready              segment=2 phase=FABRIC_REPOSITIONING checkpoint=reposition_2
40 confirmation_received         segment=2 phase=FABRIC_REPOSITIONING checkpoint=reposition_2
41 restoration_started           segment=2 phase=FABRIC_REPOSITIONING checkpoint=reposition_2
42 restoration_planned           segment=2 phase=FABRIC_REPOSITIONING checkpoint=reposition_2
43 restoration_completed         segment=2 phase=FABRIC_REPOSITIONING checkpoint=reposition_2
44 printing_resumed              segment=2 phase=FABRIC_REPOSITIONING checkpoint=-
45 segment_completed             segment=2 phase=FABRIC_REPOSITIONING checkpoint=-
46 segment_started               segment=3 phase=FABRIC_REPOSITIONING checkpoint=-
47 manufacturing_phase_changed   segment=3 phase=ALIGNMENT checkpoint=-
48 manufacturing_phase_changed   segment=3 phase=BASE_PRINTING checkpoint=-
49 checkpoint_reached            segment=3 phase=BASE_PRINTING checkpoint=insert_3
50 manufacturing_phase_changed   segment=3 phase=MATERIAL_INSERTION checkpoint=insert_3
51 checkpoint_ready              segment=3 phase=MATERIAL_INSERTION checkpoint=insert_3
52 confirmation_received         segment=3 phase=MATERIAL_INSERTION checkpoint=insert_3
53 restoration_started           segment=3 phase=MATERIAL_INSERTION checkpoint=insert_3
54 restoration_planned           segment=3 phase=MATERIAL_INSERTION checkpoint=insert_3
55 restoration_completed         segment=3 phase=MATERIAL_INSERTION checkpoint=insert_3
56 printing_resumed              segment=3 phase=MATERIAL_INSERTION checkpoint=-
57 manufacturing_phase_changed   segment=3 phase=OVERPRINTING checkpoint=-
58 manufacturing_phase_changed   segment=3 phase=FINALIZATION checkpoint=-
60 segment_completed             segment=3 phase=FINALIZATION checkpoint=-
61 job_completed                 segment=3 phase=FINALIZATION checkpoint=-
```

Restoration is separately authorized while the printing gate remains closed:

```text
insert_1: prior barrier → confirmation → M104 S200 → restoration barrier → resume
reposition_1: prior barrier → confirmation → M104 S200 → restoration barrier → resume
insert_2: prior barrier → confirmation → M104 S200 → restoration barrier → resume
reposition_2: prior barrier → confirmation → M104 S200 → restoration barrier → resume
insert_3: prior barrier → confirmation → M104 S200 → restoration barrier → resume
```
