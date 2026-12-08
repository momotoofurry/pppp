"""writes src/pc/sim/assist_world.world: the assist demo's scene (assist_ros.py OBJECTS / SHELVES) as Gazebo Classic
models. Shelves: static boards 20 x 16 x 2 cm (tops at the SHELVES heights). Objects: cylinders r 3 cm, h 10 cm,
0.1 kg, high friction and soft contacts so the 2F-85 can hold them, with AprilTag 36h11 markers (4 cm black square
inside 4.8 cm white plaque) on the -X face facing the robot. The robot is spawned at the world origin."""
import os
import sys

import cv2
import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'assist'))
import scenes as SC  # noqa: E402  (35.101: python3 make_world.py <out> [3obj | crowded | crowded12 | layout.json] [--no-tags])

args = [a for a in sys.argv[1:] if a != '--no-tags']
USE_TAGS = '--no-tags' not in sys.argv[1:]
out_path = os.path.abspath(args[0])
_o, _s = SC.load(args[1] if len(args) > 1 else '3obj')
OBJ = [tuple(map(float, p)) for p in _o]
SHELVES = [tuple(map(float, p)) for p in _s]

TAG_DIR = os.path.join(os.path.dirname(out_path), 'tags')
TAG_SIZE_M = 0.040      # 40 mm black square (--tag-size 0.04)
BORDER_M = 0.008        # 8 mm white quiet zone per side (clear contrast for OpenCV quad detector)
PLAQUE_M = TAG_SIZE_M + 2 * BORDER_M  # 56 mm total plaque


def generate_tag_assets(n_tags):
    """Generate crisp AprilTag 36h11 PNG textures and OGRE .material script for Gazebo Classic."""
    os.makedirs(TAG_DIR, exist_ok=True)
    adict = cv2.aruco.Dictionary_get(cv2.aruco.DICT_APRILTAG_36h11)
    # 8x8 cells -> 20 px/cell = 160 px tag + 32 px white border = 224 px (exact 40:56 ratio)
    tag_px, pad_px = 160, 32
    mat_lines = []
    for tid in range(n_tags):
        marker = cv2.aruco.drawMarker(adict, tid, tag_px)
        canvas = np.full((tag_px + 2 * pad_px, tag_px + 2 * pad_px), 255, dtype=np.uint8)
        canvas[pad_px:pad_px + tag_px, pad_px:pad_px + tag_px] = marker
        png_path = os.path.join(TAG_DIR, f'tag_{tid}.png')
        cv2.imwrite(png_path, canvas)
        mat_lines.append(f"""material AprilTag/Tag{tid}
{{
  technique
  {{
    pass
    {{
      lighting off
      texture_unit
      {{
        texture tag_{tid}.png
        filtering trilinear
      }}
    }}
  }}
}}
""")
    mat_path = os.path.join(TAG_DIR, 'tags.material')
    with open(mat_path, 'w', encoding='utf-8') as f:
        f.write('\n'.join(mat_lines))
    return mat_path


MAT_PATH = generate_tag_assets(len(OBJ)) if USE_TAGS else None


def shelf(i, x, y, top):
    return f"""
    <model name="shelf_{i}"><static>true</static>
      <pose>{x} {y} {top - 0.01} 0 0 0</pose>
      <link name="board">
        <collision name="c"><geometry><box><size>0.20 0.16 0.02</size></box></geometry>
          <surface><friction><ode><mu>1.0</mu><mu2>1.0</mu2></ode></friction></surface></collision>
        <visual name="v"><geometry><box><size>0.20 0.16 0.02</size></box></geometry>
          <material><ambient>0.55 0.42 0.30 1</ambient><diffuse>0.55 0.42 0.30 1</diffuse></material></visual>
      </link>
    </model>"""


def obj(i, x, y, z):
    m, r, h = 0.1, 0.03, 0.10
    ixx = m * (3 * r * r + h * h) / 12
    izz = m * r * r / 2
    # Subtle paired lab-bottle colors when tag-free (e.g. twin water bottles, amber reagent bottles, teal beakers)
    palette = [
        (0.68, 0.80, 0.88), (0.68, 0.80, 0.88),
        (0.76, 0.56, 0.34), (0.76, 0.56, 0.34),
        (0.58, 0.78, 0.72), (0.58, 0.78, 0.72),
    ]
    cr, cg, cb = palette[i % len(palette)] if not USE_TAGS else (0.75, 0.75, 0.78)
    tag_vis = '' if not USE_TAGS else f"""
        <visual name="tag_{i}">
          <pose>-{r + 0.0006:.4f} 0 0 0 0 0</pose>
          <geometry><box><size>0.001 {PLAQUE_M:.4f} {PLAQUE_M:.4f}</size></box></geometry>
          <material>
            <script>
              <uri>file://{MAT_PATH}</uri>
              <uri>file://{TAG_DIR}</uri>
              <name>AprilTag/Tag{i}</name>
            </script>
          </material>
        </visual>"""
    return f"""
    <model name="object_{i}">
      <pose>{x} {y} {z + 0.001} 0 0 0</pose>
      <link name="body">
        <inertial><mass>{m}</mass><inertia><ixx>{ixx:.6g}</ixx><iyy>{ixx:.6g}</iyy><izz>{izz:.6g}</izz>
          <ixy>0</ixy><ixz>0</ixz><iyz>0</iyz></inertia></inertial>
        <collision name="c"><geometry><cylinder><radius>{r}</radius><length>{h}</length></cylinder></geometry>
          <surface><friction><ode><mu>2.0</mu><mu2>2.0</mu2></ode></friction>
            <contact><ode><kp>1e5</kp><kd>10</kd><min_depth>0.001</min_depth><max_vel>0.1</max_vel></ode></contact>
          </surface></collision>
        <visual name="v"><geometry><cylinder><radius>{r}</radius><length>{h}</length></cylinder></geometry>
          <material><ambient>{cr} {cg} {cb} 1</ambient><diffuse>{cr} {cg} {cb} 1</diffuse></material></visual>{tag_vis}
      </link>
    </model>"""


models = ''.join(shelf(i, *s) for i, s in enumerate(SHELVES)) + ''.join(obj(i, *o) for i, o in enumerate(OBJ))
world = f"""<?xml version="1.0"?>
<sdf version="1.6">
  <world name="assist">
    <physics type="ode"><max_step_size>0.001</max_step_size><real_time_update_rate>1000</real_time_update_rate></physics>
    <include><uri>model://ground_plane</uri></include>
    <include><uri>model://sun</uri></include>
    <plugin name="gazebo_ros_state" filename="libgazebo_ros_state.so">
      <ros><namespace>/gazebo</namespace></ros><update_rate>10.0</update_rate>
    </plugin>{models}
  </world>
</sdf>
"""
open(out_path, 'w', encoding='utf-8').write(world)
if USE_TAGS:
    print('written', out_path, 'with', len(OBJ), 'AprilTag 36h11 textures in', TAG_DIR)
else:
    print('written', out_path, 'with', len(OBJ), 'tag-free objects (for depth clustering)')
