"""A two-wheel balancing robot. Run: designcheck balancer.py

The motor figures are placeholders: replace them with your motor's datasheet values.
"""
from build123d import Align, Axis, Box, Cylinder, GridLocations, Pos, fillet

from designcheck import Design, Nm, g, kg, m, mm, s

UP = (Align.CENTER, Align.CENTER, Align.MIN)
PI = 3.14159265

d = Design("balancer")

# What you can change. tol is how far a printed part may be off.
wheel = d.param("wheel_diameter", 70 * mm, min=50 * mm, max=140 * mm, tol=0.3 * mm, step=1 * mm)
plate = d.param("plate_thickness", 5 * mm, min=2 * mm, max=10 * mm, tol=0.2 * mm, step=0.2 * mm)
width = d.param("plate_width", 120 * mm, min=80 * mm, max=200 * mm, tol=0.3 * mm, step=1 * mm)
mass = d.param("robot_mass", 1.2 * kg, min=0.5 * kg, max=2.5 * kg, tol=0.05 * kg, step=0.05 * kg)

# What is fixed
MOTOR = 42.3 * mm  # NEMA 17 body
MOTOR_TORQUE = 0.25 * Nm  # each, at speed: placeholder
MOTOR_SPEED = 5 / s  # turns per second: placeholder
PUSH = 3 * m / s**2  # acceleration needed to catch a fall

# How it behaves
clearance = wheel / 2 - MOTOR / 2 - plate
torque_needed = mass * PUSH * wheel / 2
top_speed = PI * wheel * MOTOR_SPEED
plate_mass = width * (60 * mm) * plate * (1.27 * g / (1000 * mm**3))

# What must be true
d.require(clearance >= 12 * mm, "ground clearance under the motor plate")
d.require(torque_needed <= 2 * MOTOR_TORQUE * 0.6, "torque to catch a fall, with 40% to spare")
d.require(top_speed >= 0.8 * m / s, "top speed")
d.require(width >= 2 * MOTOR + 20 * mm, "both motors fit side by side with room for wiring")

# What must be true of every allowed design, not only this one
d.prove(torque_needed <= 0.35 * Nm, "motors are never asked for more than 0.35 N·m")


def motor_plate(p):
    part = fillet(Box(p.plate_width, 60, p.plate_thickness, align=UP).edges().filter_by(Axis.Z), 3)
    return part - Pos(0, 0, p.plate_thickness / 2) * (GridLocations(p.plate_width - 12, 48, 2, 2) * Cylinder(1.7, 20))


# What the real geometry must show
d.measured("plate mass", lambda p: motor_plate(p).volume * 1.27e-3, unit=g, equals=plate_mass, within=1 * g)
d.printable("motor plate", motor_plate, printer="prusa_mk3", filament="petg")
