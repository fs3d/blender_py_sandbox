bl_info = {
    "name": "Multi Inset (Interactive, LightWave-style)",
    "author": "You + ChatGPT",
    "version": (0, 2, 0),
    "blender": (4, 5, 0),
    "location": "3D Viewport > N-panel > Multi Inset",
    "description": "Chain multiple inset operations; includes a modal interactive preview.",
    "category": "Mesh",
}

import bpy
import blf
import bmesh
from bpy.types import Operator, Panel, PropertyGroup, UIList
from bpy.props import (
    BoolProperty, FloatProperty, IntProperty, CollectionProperty
)

# -----------------------------
# Data Model (one inset "step")
# -----------------------------
class MI_Step(PropertyGroup):
    thickness: FloatProperty(
        name="Thickness",
        description="Inset thickness for this step",
        default=0.02, min=-10.0, soft_min=-1.0, soft_max=1.0
    )
    depth: FloatProperty(
        name="Depth",
        description="Move faces along normals after insetting (positive = inward)",
        default=0.0, min=-10.0, soft_min=-0.5, soft_max=0.5
    )
    even: BoolProperty(
        name="Even",
        description="Use even offset (keeps widths visually consistent)",
        default=True
    )
    individual: BoolProperty(
        name="Individual",
        description="Inset each face individually",
        default=False
    )
    outset: BoolProperty(
        name="Outset",
        description="Outset instead of inset",
        default=False
    )


# -----------------------------
# UIList to edit steps
# -----------------------------
class MI_UL_Steps(UIList):
    bl_idname = "MI_UL_steps"

    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        step: MI_Step = item
        row = layout.row(align=True)
        row.prop(step, "thickness", text="T", emboss=True)
        row.prop(step, "depth", text="D", emboss=True)
        row.prop(step, "even", text="", icon='MOD_THICKNESS')
        row.prop(step, "individual", text="", icon='VERTEXSEL')
        row.prop(step, "outset", text="", icon='TRIA_RIGHT')


# -----------------------------
# Step management operators
# -----------------------------
class MI_OT_StepAdd(Operator):
    bl_idname = "mi.step_add"
    bl_label = "Add Step"
    bl_options = {'REGISTER', 'UNDO'}
    def execute(self, context):
        scn = context.scene
        item = scn.mi_steps.add()
        item.thickness = 0.02
        item.depth = 0.0
        item.even = True
        scn.mi_active_step = len(scn.mi_steps) - 1
        return {'FINISHED'}


class MI_OT_StepRemove(Operator):
    bl_idname = "mi.step_remove"
    bl_label = "Remove Step"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return len(context.scene.mi_steps) > 0

    def execute(self, context):
        scn = context.scene
        idx = scn.mi_active_step
        scn.mi_steps.remove(idx)
        scn.mi_active_step = max(0, idx - 1)
        return {'FINISHED'}


class MI_OT_StepMove(Operator):
    bl_idname = "mi.step_move"
    bl_label = "Move Step"
    bl_options = {'REGISTER', 'UNDO'}

    direction: IntProperty(default=1)  # +1 down, -1 up

    @classmethod
    def poll(cls, context):
        return len(context.scene.mi_steps) > 1

    def execute(self, context):
        scn = context.scene
        i = scn.mi_active_step
        j = i + self.direction
        if j < 0 or j >= len(scn.mi_steps):
            return {'CANCELLED'}
        scn.mi_steps.move(i, j)
        scn.mi_active_step = j
        return {'FINISHED'}


class MI_OT_StepsPreset3(Operator):
    """Quickly seed a 3-step example"""
    bl_idname = "mi.steps_preset3"
    bl_label = "Add 3-Step Preset"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        scn = context.scene
        scn.mi_steps.clear()
        for t, d in ((0.02, 0.0), (0.015, -0.005), (0.01, 0.0)):
            s = scn.mi_steps.add()
            s.thickness = t
            s.depth = d
            s.even = True
        scn.mi_active_step = len(scn.mi_steps) - 1
        return {'FINISHED'}


# -----------------------------
# Non-modal batch operator (from previous version)
# -----------------------------
class MI_OT_RunMultiInset(Operator):
    """Run chained inset operations (non-interactive). Be in Edit Mode with faces selected."""
    bl_idname = "mesh.multi_inset_chain"
    bl_label = "Run Multi Inset"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        return obj and obj.type == 'MESH'

    def _ensure_edit_face_mode(self, context):
        if context.active_object.mode != 'EDIT':
            bpy.ops.object.mode_set(mode='EDIT')
        ts = context.tool_settings
        sel_prev = ts.mesh_select_mode[:]
        ts.mesh_select_mode = (False, False, True)
        return sel_prev

    def _restore_select_mode(self, context, prev):
        context.tool_settings.mesh_select_mode = prev

    def execute(self, context):
        scn = context.scene
        if len(scn.mi_steps) == 0:
            self.report({'WARNING'}, "No steps defined.")
            return {'CANCELLED'}

        prev_mode = context.active_object.mode
        prev_sel = self._ensure_edit_face_mode(context)

        for step in scn.mi_steps:
            try:
                bpy.ops.mesh.inset(
                    thickness=step.thickness,
                    depth=step.depth,
                    use_outset=step.outset,
                    use_select_inset=True,
                    use_individual=step.individual,
                    use_even_offset=step.even,
                    release_confirm=False,
                )
            except RuntimeError as e:
                self.report({'ERROR'}, f"Inset failed on a step: {e}")
                break

        self._restore_select_mode(context, prev_sel)
        if prev_mode != 'EDIT':
            bpy.ops.object.mode_set(mode=prev_mode)
        return {'FINISHED'}


def _ensure_edit_face_mode(context):
    obj = context.active_object
    if not obj or obj.type != 'MESH':
        raise RuntimeError("Active object is not a mesh")
    if obj.mode != 'EDIT':
        bpy.ops.object.mode_set(mode='EDIT')
    context.tool_settings.mesh_select_mode = (False, False, True)
    return obj

def _selected_face_count(context):
    obj = context.active_object
    bm = bmesh.from_edit_mesh(obj.data)
    return sum(1 for f in bm.faces if f.select)

class MI_OT_MultiInsetInteractive(Operator):
    """Interactive multi-inset: drag to adjust, LMB/Enter confirm, Esc cancel."""
    bl_idname = "mesh.multi_inset_interactive"
    bl_label = "Interactive Multi Inset"
    bl_options = {'REGISTER', 'UNDO'}

    thickness_sens: FloatProperty(default=0.003, min=0.00001, max=1.0)
    depth_sens: FloatProperty(default=0.003, min=0.00001, max=1.0)
    snap_step: FloatProperty(default=0.001, min=0.000001, max=0.1)

    _draw_handle = None
    _bm_orig = None
    _obj = None
    _confirmed_upto = -1
    _active_idx = 0
    _mx0 = 0
    _my0 = 0
    _base_t = 0.0
    _base_d = 0.0
    _cur_t = 0.0
    _cur_d = 0.0
    _hdr = ""

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        return obj and obj.type == 'MESH'

    def _undo_preview(self):
        if not self._bm_orig:
            return
        bm = self._bm_orig.copy()
        bm.to_mesh(self._obj.data)
        bmesh.update_edit_mesh(self._obj.data)
        bm.free()

    def _apply_step(self, bm, step, thickness, depth):
        faces = [f for f in bm.faces if f.select]
        if not faces:
            raise RuntimeError("Inset cancelled (likely no face selection).")
        if step.individual:
            res = bmesh.ops.inset_individual(
                bm,
                faces=faces,
                thickness=thickness,
                depth=depth,
                use_even_offset=step.even,
            )
            new_faces = res.get('faces', [])
        else:
            res = bmesh.ops.inset_region(
                bm,
                faces=faces,
                thickness=thickness,
                depth=depth,
                use_outset=step.outset,
                use_even_offset=step.even,
            )
            new_faces = res.get('faces', res.get('geom', []))
        new_faces = [f for f in new_faces if isinstance(f, bmesh.types.BMFace)]
        for f in bm.faces:
            f.select = False
        for f in new_faces:
            f.select = True

    def _rebuild_preview(self, context):
        scn = context.scene
        steps = scn.mi_steps

        # Safety guards
        if not steps:
            self._hdr = "No steps defined."
            return
        if self._active_idx < 0 or self._active_idx >= len(steps):
            self._hdr = "Active step out of range."
            return

        _ensure_edit_face_mode(context)

        # Build preview from original BMesh
        bm = self._bm_orig.copy()
        if self._confirmed_upto == -1 and not any(f.select for f in bm.faces):
            self._hdr = "Select at least one face to start."
            bm.free()
            return

        # Reapply confirmed steps
        for i in range(self._confirmed_upto + 1):
            s = steps[i]
            self._apply_step(bm, s, s.thickness, s.depth)

        # Apply current preview step
        s = steps[self._active_idx]
        self._apply_step(bm, s, self._cur_t, self._cur_d)

        bm.to_mesh(self._obj.data)
        bmesh.update_edit_mesh(self._obj.data)
        bm.free()

        self._hdr = (
            f"Multi Inset (Interactive)  |  Step {self._active_idx + 1}/{len(steps)}  "
            f"|  Thickness: {self._cur_t:.6f}  Depth: {self._cur_d:.6f}  "
            f"|  LMB/Enter: Confirm  •  Esc/RMB: Cancel  •  Shift+Drag: Depth  •  Ctrl: Snap"
        )

    def _draw_callback(self, _ctx):
        try:
            font_id = 0
            blf.size(font_id, 14)
            blf.position(font_id, 20, 40, 0)
            blf.color(font_id, 1.0, 1.0, 1.0, 1.0)
            blf.draw(font_id, self._hdr)
        except Exception:
            pass

    def invoke(self, context, event):
        scn = context.scene
        steps = scn.mi_steps

        # Ensure edit/face mode and a valid selection
        try:
            _ensure_edit_face_mode(context)
        except RuntimeError as e:
            self.report({'ERROR'}, str(e))
            return {'CANCELLED'}

        if _selected_face_count(context) == 0:
            self.report({'WARNING'}, "Select at least one face before starting.")
            return {'CANCELLED'}

        # Make sure we have at least one step
        if len(steps) == 0:
            s = scn.mi_steps.add()
            s.thickness = 0.02
            s.depth = 0.0
            s.even = True

        self._obj = context.active_object
        self._bm_orig = bmesh.from_edit_mesh(self._obj.data).copy()

        self._active_idx = 0
        self._confirmed_upto = -1
        self._mx0, self._my0 = event.mouse_x, event.mouse_y

        step0 = scn.mi_steps[self._active_idx]
        self._base_t = step0.thickness
        self._base_d = step0.depth
        self._cur_t = self._base_t
        self._cur_d = self._base_d
        self._hdr = "Starting…"

        self._rebuild_preview(context)

        self._draw_handle = bpy.types.SpaceView3D.draw_handler_add(
            self._draw_callback, (context,), 'WINDOW', 'POST_PIXEL'
        )
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def modal(self, context, event):
        scn = context.scene
        steps = scn.mi_steps

        # Safety: if steps got emptied somehow, bail gracefully
        if not steps:
            self._undo_preview()
            self._finish(context)
            self.report({'WARNING'}, "No steps to run.")
            return {'CANCELLED'}

        if event.type == 'MOUSEMOVE':
            dx = event.mouse_x - self._mx0
            dy = event.mouse_y - self._my0

            t = self._base_t + dx * self.thickness_sens
            d = self._base_d + (dy * self.depth_sens if event.shift else 0.0)

            if event.ctrl:
                st = self.snap_step
                t = round(t / st) * st
                d = round(d / st) * st

            self._cur_t = t
            self._cur_d = d

            try:
                self._rebuild_preview(context)
            except Exception as e:
                self._hdr = f"Preview failed: {e}"
            return {'RUNNING_MODAL'}

        if event.type in {'LEFTMOUSE', 'RET', 'NUMPAD_ENTER'} and event.value == 'PRESS':
            steps[self._active_idx].thickness = self._cur_t
            steps[self._active_idx].depth = self._cur_d
            self._confirmed_upto = self._active_idx

            if self._active_idx + 1 >= len(steps):
                self._finish(context)
                return {'FINISHED'}

            self._active_idx += 1
            self._mx0, self._my0 = event.mouse_x, event.mouse_y
            self._base_t = steps[self._active_idx].thickness
            self._base_d = steps[self._active_idx].depth
            self._cur_t = self._base_t
            self._cur_d = self._base_d
            self._rebuild_preview(context)
            return {'RUNNING_MODAL'}

        if event.type in {'RIGHTMOUSE', 'ESC'} and event.value == 'PRESS':
            self._undo_preview()
            self._finish(context)
            return {'CANCELLED'}

        if event.type == 'R' and event.value == 'PRESS':
            self._cur_t = self._base_t
            self._cur_d = self._base_d
            self._rebuild_preview(context)
            return {'RUNNING_MODAL'}

        return {'RUNNING_MODAL'}

    def _finish(self, context):
        if self._draw_handle:
            bpy.types.SpaceView3D.draw_handler_remove(self._draw_handle, 'WINDOW')
            self._draw_handle = None
        if self._bm_orig:
            self._bm_orig.free()
            self._bm_orig = None
        self._obj = None

    def cancel(self, context):
        self._undo_preview()
        self._finish(context)

# -----------------------------
# Panel
# -----------------------------
class MI_PT_Panel(Panel):
    bl_label = "Multi Inset"
    bl_idname = "MI_PT_panel"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Multi Inset"

    def draw(self, context):
        scn = context.scene
        layout = self.layout

        row = layout.row()
        row.template_list("MI_UL_steps", "", scn, "mi_steps", scn, "mi_active_step", rows=3)

        col = row.column(align=True)
        col.operator("mi.step_add", icon='ADD', text="")
        col.operator("mi.step_remove", icon='REMOVE', text="")
        col.separator()
        up = col.operator("mi.step_move", icon='TRIA_UP', text="")
        up.direction = -1
        down = col.operator("mi.step_move", icon='TRIA_DOWN', text="")
        down.direction = +1

        layout.operator("mi.steps_preset3", icon='SEQ_SEQUENCER')

        layout.separator()
        layout.operator("mesh.multi_inset_chain", icon='MOD_SOLIDIFY', text="Run (Non-Interactive)")
        layout.operator("mesh.multi_inset_interactive", icon='VIEW_PAN', text="Run Interactive (Modal)")


# -----------------------------
# Registration
# -----------------------------
classes = (
    MI_Step,
    MI_UL_Steps,
    MI_OT_StepAdd,
    MI_OT_StepRemove,
    MI_OT_StepMove,
    MI_OT_StepsPreset3,
    MI_OT_RunMultiInset,
    MI_OT_MultiInsetInteractive,
    MI_PT_Panel,
)

def register():
    for c in classes:
        bpy.utils.register_class(c)
    bpy.types.Scene.mi_steps = CollectionProperty(type=MI_Step)
    bpy.types.Scene.mi_active_step = IntProperty(default=0)

def unregister():
    del bpy.types.Scene.mi_steps
    del bpy.types.Scene.mi_active_step
    for c in reversed(classes):
        bpy.utils.unregister_class(c)

if __name__ == "__main__":
    register()
