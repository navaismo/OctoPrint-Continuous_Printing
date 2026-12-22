# Magnetic fabric grips

We used Type B grips to keep the fabric tensioned during the physical proof of concept. The design has bottom-mounted magnets and fabric-gripping teeth. The tested grip measured 4.32 mm high; the job used an inter-segment clearance of Z10 mm. These measurements describe one setup, not a general clearance guarantee.

Keep the fabric taut and place grips outside printing geometry and low-Z travel paths. Check the complete toolhead, probe, material and fixture envelope for each job, including after repositioning the fabric. The configured inter-segment Z only applies to the corresponding generated transition; it does not raise all slicer travel movements.

The original [OpenSCAD design](designs/magnetic-grips/Continuous_Grip_v02.scad) and [Type B STL](designs/magnetic-grips/TypeB_Grip_v02.stl) are included. The SCAD defaults to Type B in its installed orientation; its comments describe the print orientation for export. Check the model, magnet fit and printed dimensions before use. The measured physical height should not be inferred solely from the model.
