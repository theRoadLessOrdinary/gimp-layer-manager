#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import gi
gi.require_version('Gimp', '3.0')
gi.require_version('GimpUi', '3.0')
gi.require_version('Gtk', '3.0')
gi.require_version('Gdk', '3.0')
from gi.repository import Gimp, GimpUi, GLib, Gtk, Gdk
import sys
import json
import os

#------------------------------------------------------------------------------
# Layer helpers
#------------------------------------------------------------------------------
def get_all_layers(image):
    result = []
    def _walk(layers):
        for layer in layers:
            result.append(layer)
            children = layer.get_children() if hasattr(layer, 'get_children') else []
            if children:
                _walk(children)
    _walk(image.get_layers())
    return result

def get_active_layer(image, drawables=None):
    if drawables:
        for d in drawables:
            if isinstance(d, Gimp.Layer):
                return d
    selected = image.get_selected_drawables()
    for d in selected:
        if isinstance(d, Gimp.Layer):
            return d
    layers = image.get_layers()
    return layers[0] if layers else None

def get_active_index(image, drawables=None):
    active = get_active_layer(image, drawables)
    if not active:
        return -1
    active_id = active.get_id()
    for i, layer in enumerate(get_all_layers(image)):
        if layer.get_id() == active_id:
            return i
    return -1

def get_all_children(layer):
    result = []
    children = layer.get_children() if hasattr(layer, 'get_children') else []
    for child in children:
        result.append(child)
        result.extend(get_all_children(child))
    return result

def get_ignored(image):
    """Return set of layer IDs marked as ignored via parasite.
    If a group is ignored, all its descendants are also ignored."""
    ignored = set()
    for layer in get_all_layers(image):
        try:
            if layer.get_parasite('lm-ignore'):
                ignored.add(layer.get_id())
                for child in get_all_children(layer):
                    ignored.add(child.get_id())
        except Exception:
            pass
    return ignored

def is_group(layer):
    return isinstance(layer, Gimp.GroupLayer)

def active_is_group(drawables):
    if drawables:
        for d in drawables:
            if isinstance(d, Gimp.Layer):
                return is_group(d)
    return False

def type_filter(layers, drawables):
    """Keep only layers matching the type (group vs non-group) of the active layer."""
    if active_is_group(drawables):
        return [l for l in layers if is_group(l)]
    else:
        return [l for l in layers if not is_group(l)]

def layers_selected(image, drawables=None):
    ignored = get_ignored(image)
    selected = image.get_selected_drawables()
    return [d for d in selected if isinstance(d, Gimp.Layer) and d.get_id() not in ignored]

def layers_above(image, drawables=None):
    idx = get_active_index(image, drawables)
    if idx < 0: return []
    ignored = get_ignored(image)
    candidates = [l for l in get_all_layers(image)[:idx] if l.get_id() not in ignored]
    return type_filter(candidates, drawables)

def layers_below(image, drawables=None):
    idx = get_active_index(image, drawables)
    if idx < 0: return []
    ignored = get_ignored(image)
    candidates = [l for l in get_all_layers(image)[idx + 1:] if l.get_id() not in ignored]
    return type_filter(candidates, drawables)

def layers_other(image, drawables=None):
    idx = get_active_index(image, drawables)
    if idx < 0: return []
    all_layers = get_all_layers(image)
    ignored = get_ignored(image)
    candidates = [l for l in (all_layers[:idx] + all_layers[idx + 1:]) if l.get_id() not in ignored]
    return type_filter(candidates, drawables)

def layers_all(image, drawables=None):
    ignored = get_ignored(image)
    candidates = [l for l in get_all_layers(image) if l.get_id() not in ignored]
    return type_filter(candidates, drawables)

def apply_op(image, layers, op):
    image.undo_group_start()
    for layer in layers:
        op(layer)
    image.undo_group_end()
    Gimp.displays_flush()

def match_filter(name, pattern):
    if not pattern or pattern == '*':
        return True
    name = name.lower()
    pattern = pattern.lower()
    if pattern.endswith('*') and not pattern.startswith('*'):
        return name.startswith(pattern[:-1])
    if pattern.startswith('*') and not pattern.endswith('*'):
        return name.endswith(pattern[1:])
    return pattern.strip('*') in name

def filter_layers(layers, pattern):
    if not pattern or pattern == '*':
        return layers
    return [l for l in layers if match_filter(l.get_name(), pattern)]

def resolve_scope(image, scope, pattern='', drawables=None):
    if scope == 'all':        layers = layers_all(image, drawables)
    elif scope == 'others':   layers = layers_other(image, drawables)
    elif scope == 'above':    layers = layers_above(image, drawables)
    elif scope == 'below':    layers = layers_below(image, drawables)
    elif scope == 'selected': layers = layers_selected(image, drawables)
    else:                     layers = layers_all(image, drawables)
    return filter_layers(layers, pattern)

def resolve_groups(image, scope, pattern='', drawables=None):
    return [l for l in resolve_scope(image, scope, pattern, drawables) if is_group(l)]

def toggle_ignore(image, drawables=None):
    layer = get_active_layer(image, drawables)
    if not layer:
        return
    image.undo_group_start()
    if layer.get_parasite('lm-ignore'):
        layer.detach_parasite('lm-ignore')
        name = layer.get_name()
        if name.startswith('[i] '):
            layer.set_name(name[4:])
    else:
        parasite = Gimp.Parasite.new('lm-ignore', Gimp.PARASITE_PERSISTENT, b'1')
        layer.attach_parasite(parasite)
        name = layer.get_name()
        if not name.startswith('[i] '):
            layer.set_name('[i] ' + name)
    image.undo_group_end()
    Gimp.displays_flush()

def clear_all_ignores(image):
    image.undo_group_start()
    for layer in get_all_layers(image):
        try:
            if layer.get_parasite('lm-ignore'):
                layer.detach_parasite('lm-ignore')
                name = layer.get_name()
                if name.startswith('[i] '):
                    layer.set_name(name[4:])
        except Exception:
            pass
    image.undo_group_end()
    Gimp.displays_flush()

def delete_selected(image):
    """Delete all currently selected layers/groups."""
    selected = image.get_selected_drawables()
    if not selected:
        return
    image.undo_group_start()
    for layer in selected:
        if isinstance(layer, Gimp.Layer):
            image.remove_layer(layer)
    image.undo_group_end()
    Gimp.displays_flush()

def _resolve_insert_pos(image, active, above):
    """Return (insert_parent, position) for inserting layers relative to active."""
    parent = active.get_parent() if active and hasattr(active, 'get_parent') else None
    if active and is_group(active):
        return active, 0 if above else -1
    elif parent and isinstance(parent, Gimp.GroupLayer):
        siblings = list(parent.get_children())
        try:
            idx = next(i for i, c in enumerate(siblings) if c.get_id() == active.get_id())
        except StopIteration:
            idx = 0
        return parent, idx if above else idx + 1
    else:
        top = image.get_layers()
        try:
            idx = next(i for i, l in enumerate(top) if l.get_id() == active.get_id())
        except StopIteration:
            idx = 0
        return None, idx if above else idx + 1

def add_layers(image, active, count, prefix, above, counter):
    """Add count new layers relative to active layer.
    - active is a group: add as children inside the group
    - active is a layer in a group: add as siblings in that group
    - active is a top-level layer: add at root level
    above=True inserts above/before, above=False inserts below/after.
    Returns updated counter."""
    if not active or count < 1:
        return counter

    insert_parent, position = _resolve_insert_pos(image, active, above)

    image.undo_group_start()
    width  = image.get_width()
    height = image.get_height()
    for n in range(count):
        name = f"{prefix} {counter}"
        counter += 1
        layer = Gimp.Layer.new(image, name, width, height,
                               Gimp.ImageType.RGBA_IMAGE, 100,
                               Gimp.LayerMode.NORMAL)
        pos = position if above else position + n
        image.insert_layer(layer, insert_parent, pos)
    image.undo_group_end()
    Gimp.displays_flush()
    return counter

def _topmost_selected_insert_pos(image, id_set, all_layers):
    """Find the topmost layer among id_set (by flat position) and return
    (top_layer, insert_parent, pos) for inserting a new item at its place."""
    top_layer = None
    for l in all_layers:
        if l.get_id() in id_set:
            top_layer = l
            break
    if not top_layer:
        return None, None, 0

    parent = top_layer.get_parent() if hasattr(top_layer, 'get_parent') else None
    insert_parent = parent if (parent and isinstance(parent, Gimp.GroupLayer)) else None
    if insert_parent:
        siblings = list(insert_parent.get_children())
        try:
            pos = next(i for i, c in enumerate(siblings) if c.get_id() == top_layer.get_id())
        except StopIteration:
            pos = 0
    else:
        top_level = image.get_layers()
        try:
            pos = next(i for i, l in enumerate(top_level) if l.get_id() == top_layer.get_id())
        except StopIteration:
            pos = 0
    return top_layer, insert_parent, pos

def create_group_from_selected(image, name, group_counter, include_selected=True):
    """Create a new group at the position of the topmost selected layer.
    If include_selected is True, move all selected layers into it.
    Returns updated counter."""
    selected = [d for d in image.get_selected_drawables() if isinstance(d, Gimp.Layer)]
    if not selected:
        return group_counter

    all_layers = get_all_layers(image)
    id_set = {l.get_id() for l in selected}
    top_layer, insert_parent, pos = _topmost_selected_insert_pos(image, id_set, all_layers)
    if not top_layer:
        return group_counter

    group_name = f"{name} {group_counter}"
    group_counter += 1

    image.undo_group_start()
    group = Gimp.GroupLayer.new(image, group_name)
    image.insert_layer(group, insert_parent, pos)
    if include_selected:
        # reorder_item with position -1 inserts at the top of the group, so
        # process bottom-most selected layer first to preserve original order
        for layer in reversed([l for l in all_layers if l.get_id() in id_set]):
            image.reorder_item(layer, group, -1)
    image.undo_group_end()
    Gimp.displays_flush()
    return group_counter

def new_layer_from_selected(image):
    """Like GIMP's 'New from Visible', but the source set is the currently
    selected layers/groups (each rendered with its own existing visibility/
    opacity/mode) instead of whatever happens to be visible. Non-destructive:
    original layers are untouched. Returns the new layer, or None."""
    selected = [d for d in image.get_selected_drawables() if isinstance(d, Gimp.Layer)]
    if not selected:
        return None

    all_layers = get_all_layers(image)
    id_set = {l.get_id() for l in selected}
    top_layer, insert_parent, pos = _topmost_selected_insert_pos(image, id_set, all_layers)
    if not top_layer:
        return None

    # Force on: selected items themselves, plus any ancestor groups they need
    # to actually render (otherwise a hidden parent group would blank them out).
    force_visible_ids = set(id_set)
    for l in selected:
        p = l.get_parent() if hasattr(l, 'get_parent') else None
        while p:
            force_visible_ids.add(p.get_id())
            p = p.get_parent() if hasattr(p, 'get_parent') else None

    # Descendants of a selected group keep their own existing visibility, so
    # the group renders exactly as it currently looks, instead of being
    # force-hidden by the "everything else off" pass below.
    protected_ids = set()
    for l in selected:
        if is_group(l):
            protected_ids.update(c.get_id() for c in get_all_children(l))

    force_true_idx = {i for i, l in enumerate(all_layers) if l.get_id() in force_visible_ids}
    protected_idx  = {i for i, l in enumerate(all_layers) if l.get_id() in protected_ids}

    dup_image = image.duplicate()
    dup_layers = get_all_layers(dup_image)
    if len(dup_layers) != len(all_layers):
        dup_image.delete()
        return None

    for i, layer in enumerate(dup_layers):
        if i in force_true_idx:
            layer.set_visible(True)
        elif i not in protected_idx:
            layer.set_visible(False)

    merged = dup_image.merge_visible_layers(Gimp.MergeType.CLIP_TO_IMAGE)
    if not merged:
        dup_image.delete()
        return None

    new_layer = Gimp.Layer.new_from_drawable(merged, image)
    new_layer.set_name(f"{top_layer.get_name()} (from selected)")
    dup_image.delete()

    image.undo_group_start()
    image.insert_layer(new_layer, insert_parent, pos)
    image.undo_group_end()
    Gimp.displays_flush()
    return new_layer

SETS_FILE = os.path.expanduser('~/.config/GIMP/3.2/layer-manager-sets.json')

def load_sets():
    try:
        with open(SETS_FILE) as f:
            return json.load(f)
    except Exception:
        return {}

def save_sets(sets):
    try:
        with open(SETS_FILE, 'w') as f:
            json.dump(sets, f, indent=2)
    except Exception:
        pass

#------------------------------------------------------------------------------
# Layers state (named views): visibility/lock/expanded snapshot, matched by
# layer name on restore since layer IDs don't persist across sessions.
#------------------------------------------------------------------------------
STATES_FILE = os.path.expanduser('~/.config/GIMP/3.2/layer-manager-states.json')

def load_states():
    try:
        with open(STATES_FILE) as f:
            return json.load(f)
    except Exception:
        return {}

def save_states(states):
    try:
        with open(STATES_FILE, 'w') as f:
            json.dump(states, f, indent=2)
    except Exception:
        pass

def capture_layers_state(image):
    """Snapshot visibility/lock/expanded for every layer, keyed by name.
    If names repeat, the last layer with that name wins the snapshot."""
    state = {}
    for layer in get_all_layers(image):
        entry = {'visible': layer.get_visible(), 'locked': layer.get_lock_alpha()}
        if is_group(layer):
            entry['expanded'] = layer.get_expanded()
        state[layer.get_name()] = entry
    return state

def apply_layers_state(image, state):
    """Restore a snapshot from capture_layers_state. Layers whose name isn't
    in the snapshot (added/renamed since save) are left untouched."""
    image.undo_group_start()
    for layer in get_all_layers(image):
        entry = state.get(layer.get_name())
        if not entry:
            continue
        layer.set_visible(entry.get('visible', layer.get_visible()))
        layer.set_lock_alpha(entry.get('locked', layer.get_lock_alpha()))
        if is_group(layer) and 'expanded' in entry:
            layer.set_expanded(entry['expanded'])
    image.undo_group_end()
    Gimp.displays_flush()

#------------------------------------------------------------------------------
# Operation dispatch
#------------------------------------------------------------------------------
OPS = {
    'layer-manager-show-all':          (lambda i, p, d: resolve_scope(i,  'all',      p, d), lambda l: l.set_visible(True)),
    'layer-manager-show-other':        (lambda i, p, d: resolve_scope(i,  'others',   p, d), lambda l: l.set_visible(True)),
    'layer-manager-show-above':        (lambda i, p, d: resolve_scope(i,  'above',    p, d), lambda l: l.set_visible(True)),
    'layer-manager-show-below':        (lambda i, p, d: resolve_scope(i,  'below',    p, d), lambda l: l.set_visible(True)),
    'layer-manager-hide-all':          (lambda i, p, d: resolve_scope(i,  'all',      p, d), lambda l: l.set_visible(False)),
    'layer-manager-hide-other':        (lambda i, p, d: resolve_scope(i,  'others',   p, d), lambda l: l.set_visible(False)),
    'layer-manager-hide-above':        (lambda i, p, d: resolve_scope(i,  'above',    p, d), lambda l: l.set_visible(False)),
    'layer-manager-hide-below':        (lambda i, p, d: resolve_scope(i,  'below',    p, d), lambda l: l.set_visible(False)),
    'layer-manager-toggle-vis-all':    (lambda i, p, d: resolve_scope(i,  'all',      p, d), lambda l: l.set_visible(not l.get_visible())),
    'layer-manager-toggle-vis-other':  (lambda i, p, d: resolve_scope(i,  'others',   p, d), lambda l: l.set_visible(not l.get_visible())),
    'layer-manager-toggle-vis-above':  (lambda i, p, d: resolve_scope(i,  'above',    p, d), lambda l: l.set_visible(not l.get_visible())),
    'layer-manager-toggle-vis-below':  (lambda i, p, d: resolve_scope(i,  'below',    p, d), lambda l: l.set_visible(not l.get_visible())),
    'layer-manager-lock-all':          (lambda i, p, d: resolve_scope(i,  'all',      p, d), lambda l: l.set_lock_alpha(True)),
    'layer-manager-lock-other':        (lambda i, p, d: resolve_scope(i,  'others',   p, d), lambda l: l.set_lock_alpha(True)),
    'layer-manager-lock-above':        (lambda i, p, d: resolve_scope(i,  'above',    p, d), lambda l: l.set_lock_alpha(True)),
    'layer-manager-lock-below':        (lambda i, p, d: resolve_scope(i,  'below',    p, d), lambda l: l.set_lock_alpha(True)),
    'layer-manager-unlock-all':        (lambda i, p, d: resolve_scope(i,  'all',      p, d), lambda l: l.set_lock_alpha(False)),
    'layer-manager-unlock-other':      (lambda i, p, d: resolve_scope(i,  'others',   p, d), lambda l: l.set_lock_alpha(False)),
    'layer-manager-unlock-above':      (lambda i, p, d: resolve_scope(i,  'above',    p, d), lambda l: l.set_lock_alpha(False)),
    'layer-manager-unlock-below':      (lambda i, p, d: resolve_scope(i,  'below',    p, d), lambda l: l.set_lock_alpha(False)),
    'layer-manager-toggle-lock-all':   (lambda i, p, d: resolve_scope(i,  'all',      p, d), lambda l: l.set_lock_alpha(not l.get_lock_alpha())),
    'layer-manager-toggle-lock-other': (lambda i, p, d: resolve_scope(i,  'others',   p, d), lambda l: l.set_lock_alpha(not l.get_lock_alpha())),
    'layer-manager-toggle-lock-above': (lambda i, p, d: resolve_scope(i,  'above',    p, d), lambda l: l.set_lock_alpha(not l.get_lock_alpha())),
    'layer-manager-toggle-lock-below': (lambda i, p, d: resolve_scope(i,  'below',    p, d), lambda l: l.set_lock_alpha(not l.get_lock_alpha())),
    'layer-manager-collapse-all':      (lambda i, p, d: resolve_groups(i, 'all',      p, d), lambda l: l.set_expanded(False)),
    'layer-manager-collapse-other':    (lambda i, p, d: resolve_groups(i, 'others',   p, d), lambda l: l.set_expanded(False)),
    'layer-manager-collapse-above':    (lambda i, p, d: resolve_groups(i, 'above',    p, d), lambda l: l.set_expanded(False)),
    'layer-manager-collapse-below':    (lambda i, p, d: resolve_groups(i, 'below',    p, d), lambda l: l.set_expanded(False)),
    'layer-manager-expand-all':        (lambda i, p, d: resolve_groups(i, 'all',      p, d), lambda l: l.set_expanded(True)),
    'layer-manager-expand-other':      (lambda i, p, d: resolve_groups(i, 'others',   p, d), lambda l: l.set_expanded(True)),
    'layer-manager-expand-above':      (lambda i, p, d: resolve_groups(i, 'above',    p, d), lambda l: l.set_expanded(True)),
    'layer-manager-expand-below':      (lambda i, p, d: resolve_groups(i, 'below',    p, d), lambda l: l.set_expanded(True)),
}

#------------------------------------------------------------------------------
# Panel builder
#------------------------------------------------------------------------------
def create_panel(drawables=None):
    state = {'last_op': None}

    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
    box.set_border_width(8)

    notebook = Gtk.Notebook()
    box.pack_start(notebook, True, True, 0)

    def make_tab(title):
        tab = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        tab.set_border_width(10)
        tab_lbl = Gtk.Label(label=title)
        tab_lbl.set_margin_start(12)
        tab_lbl.set_margin_end(12)
        tab_lbl.set_margin_top(4)
        tab_lbl.set_margin_bottom(4)
        notebook.append_page(tab, tab_lbl)
        return tab

    def _set_busy(widget, busy):
        """Show/hide a wait cursor over the dialog while a slow op runs."""
        win = widget.get_toplevel()
        gdk_win = win.get_window() if win and win.get_window() else None
        if not gdk_win:
            return
        gdk_win.set_cursor(
            Gdk.Cursor.new_from_name(Gdk.Display.get_default(), 'wait') if busy else None)
        while Gtk.events_pending():
            Gtk.main_iteration()

    def with_busy(widget, fn):
        _set_busy(widget, True)
        try:
            fn()
        finally:
            _set_busy(widget, False)

    tab_ops    = make_tab('Batch Ops')
    tab_layers = make_tab('Layers')
    tab_sets   = make_tab('Sets')
    tab_ignore = make_tab('Ignore')

    def get_image():
        images = Gimp.get_images()
        return images[0] if images else None

    def get_scope():
        if scope_selected.get_active(): return 'selected'
        if scope_others.get_active():   return 'others'
        if scope_above.get_active():    return 'above'
        if scope_below.get_active():    return 'below'
        return 'all'

    def get_filter():
        return filter_entry.get_text().strip()

    def on_filter_changed(widget):
        has_filter = bool(filter_entry.get_text().strip())
        for btn in scope_buttons:
            btn.set_sensitive(not has_filter)

    def run_op(op):
        state['last_op'] = op
        image = get_image()
        if image:
            active_drawables = image.get_selected_drawables() or drawables
            op(image, get_scope(), get_filter(), active_drawables)

    def on_filter_enter(widget):
        if state['last_op']:
            run_op(state['last_op'])

    def on_clear(widget):
        # Clear text only — do not re-run op
        filter_entry.set_text('')

    def on_toggle_ignore(widget):
        image = get_image()
        if image:
            active_drawables = image.get_selected_drawables() or drawables
            toggle_ignore(image, active_drawables)

    def make_btn(label, op):
        btn = Gtk.Button(label=label)
        def on_click(w):
            _set_busy(w, True)
            try:
                run_op(op)
            finally:
                _set_busy(w, False)
        btn.connect('clicked', on_click)
        return btn

    def make_frame(title):
        """Gtk.Frame with padded legend label and outer margin for section spacing."""
        lbl = Gtk.Label(label=f' {title} ')
        frame = Gtk.Frame()
        frame.set_label_widget(lbl)
        frame.set_margin_top(4)
        frame.set_margin_bottom(4)
        inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        inner.set_border_width(8)
        frame.add(inner)
        return frame, inner

    def add_blurb(inner, text):
        """Small italic explanatory line at the top of a frame's contents."""
        lbl = Gtk.Label()
        lbl.set_markup(f'<small><i>{GLib.markup_escape_text(text, -1)}</i></small>')
        lbl.set_line_wrap(True)
        lbl.set_xalign(0)
        lbl.set_margin_bottom(4)
        inner.pack_start(lbl, False, False, 0)

    # ── Filter / Scope frame ──────────────────────────────────────────────────
    fs_frame, fs_box = make_frame('Filter / Scope')
    tab_ops.pack_start(fs_frame, False, False, 0)
    add_blurb(fs_box, 'Filter narrows by layer name; Scope picks which layers the '
                       'Visibility/Lock/Groups buttons below act on.')

    filter_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
    filter_entry = Gtk.Entry()
    filter_entry.set_placeholder_text('contains  text*  *text')
    filter_entry.set_tooltip_text('Empty=all  text=contains  text*=starts with  *text=ends with')
    filter_entry.connect('activate', on_filter_enter)
    filter_entry.connect('changed', on_filter_changed)
    clear_btn = Gtk.Button(label='Clear')
    clear_btn.connect('clicked', on_clear)
    filter_box.pack_start(Gtk.Label(label='Filter:'), False, False, 0)
    filter_box.pack_start(filter_entry, True, True, 0)
    filter_box.pack_start(clear_btn, False, False, 0)
    fs_box.pack_start(filter_box, False, False, 0)

    # Scope — horizontal wrapping flow box
    scope_flow = Gtk.FlowBox()
    scope_flow.set_selection_mode(Gtk.SelectionMode.NONE)
    scope_flow.set_max_children_per_line(10)
    scope_flow.set_column_spacing(4)
    scope_flow.set_row_spacing(2)
    scope_all      = Gtk.RadioButton.new_with_label(None, 'All')
    scope_others   = Gtk.RadioButton.new_with_label_from_widget(scope_all, 'Others')
    scope_above    = Gtk.RadioButton.new_with_label_from_widget(scope_all, 'Above')
    scope_below    = Gtk.RadioButton.new_with_label_from_widget(scope_all, 'Below')
    scope_selected = Gtk.RadioButton.new_with_label_from_widget(scope_all, 'Selected')
    scope_buttons  = [scope_all, scope_others, scope_above, scope_below, scope_selected]
    for btn in scope_buttons:
        scope_flow.add(btn)
    scope_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
    scope_label = Gtk.Label(label='Scope:')
    scope_row.pack_start(scope_label, False, False, 0)
    scope_row.pack_start(scope_flow, True, True, 0)
    fs_box.pack_start(scope_row, False, False, 0)

    # ── Visibility / Lock / Groups frames (side by side) ───────────────────────
    vlg_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
    tab_ops.pack_start(vlg_row, False, False, 0)

    vis_frame, vis_inner = make_frame('Visibility')
    vlg_row.pack_start(vis_frame, True, True, 0)
    add_blurb(vis_inner, 'Show, hide, or toggle visibility for the current scope.')
    vis_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
    for lbl, fn in [
        ('Show',   lambda img, sc, pt, d: apply_op(img, resolve_scope(img, sc, pt, d), lambda l: l.set_visible(True))),
        ('Hide',   lambda img, sc, pt, d: apply_op(img, resolve_scope(img, sc, pt, d), lambda l: l.set_visible(False))),
        ('Toggle', lambda img, sc, pt, d: apply_op(img, resolve_scope(img, sc, pt, d), lambda l: l.set_visible(not l.get_visible()))),
    ]:
        vis_box.pack_start(make_btn(lbl, fn), False, False, 0)
    vis_inner.pack_start(vis_box, False, False, 0)

    lock_frame, lock_inner = make_frame('Lock')
    vlg_row.pack_start(lock_frame, True, True, 0)
    add_blurb(lock_inner, 'Lock, unlock, or toggle alpha lock for the current scope.')
    lock_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
    for lbl, fn in [
        ('Lock',   lambda img, sc, pt, d: apply_op(img, resolve_scope(img, sc, pt, d), lambda l: l.set_lock_alpha(True))),
        ('Unlock', lambda img, sc, pt, d: apply_op(img, resolve_scope(img, sc, pt, d), lambda l: l.set_lock_alpha(False))),
        ('Toggle', lambda img, sc, pt, d: apply_op(img, resolve_scope(img, sc, pt, d), lambda l: l.set_lock_alpha(not l.get_lock_alpha()))),
    ]:
        lock_box.pack_start(make_btn(lbl, fn), False, False, 0)
    lock_inner.pack_start(lock_box, False, False, 0)

    grp_frame, grp_inner = make_frame('Groups')
    vlg_row.pack_start(grp_frame, True, True, 0)
    add_blurb(grp_inner, 'Expand or collapse group layers in the current scope.')
    grp_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
    for lbl, fn in [
        ('Collapse', lambda img, sc, pt, d: apply_op(img, resolve_groups(img, sc, pt, d), lambda l: l.set_expanded(False))),
        ('Expand',   lambda img, sc, pt, d: apply_op(img, resolve_groups(img, sc, pt, d), lambda l: l.set_expanded(True))),
    ]:
        grp_box.pack_start(make_btn(lbl, fn), False, False, 0)
    grp_inner.pack_start(grp_box, False, False, 0)

    # ── Add Layers frame ──────────────────────────────────────────────────────
    layer_counter = [1]
    group_counter = [1]
    sets_data     = [load_sets()]
    states_data   = [load_states()]

    def refresh_sets_combo():
        sets_combo.remove_all()
        sets_combo.append_text('-- saved sets --')
        for name in sorted(sets_data[0].keys()):
            sets_combo.append_text(name)
        sets_combo.set_active(0)

    def on_add_layers(above):
        image = get_image()
        if not image:
            return
        active_drawables = image.get_selected_drawables() or drawables
        active = get_active_layer(image, active_drawables)
        count  = int(add_count_spin.get_value())
        prefix = add_prefix_entry.get_text().strip() or 'new layer'
        layer_counter[0] = add_layers(image, active, count, prefix, above, layer_counter[0])

    def on_add_from_set(widget):
        image = get_image()
        if not image:
            return
        idx = sets_combo.get_active()
        if idx <= 0:
            return
        set_name = sets_combo.get_active_text()
        names = sets_data[0].get(set_name, [])
        if not names:
            return
        active_drawables = image.get_selected_drawables() or drawables
        active = get_active_layer(image, active_drawables)
        # Always insert above the topmost selected layer (or top of group if group selected)
        parent, position = _resolve_insert_pos(image, active, True)
        image.undo_group_start()
        width, height = image.get_width(), image.get_height()
        # Reverse so first name in set lands on top
        for name in reversed(names):
            layer = Gimp.Layer.new(image, name, width, height,
                                   Gimp.ImageType.RGBA_IMAGE, 100,
                                   Gimp.LayerMode.NORMAL)
            image.insert_layer(layer, parent, position)
        image.undo_group_end()
        Gimp.displays_flush()

    def on_save_set(widget):
        image = get_image()
        if not image:
            return
        selected = [d for d in image.get_selected_drawables() if isinstance(d, Gimp.Layer)]
        if len(selected) < 2:
            return
        set_name = set_name_entry.get_text().strip()
        if not set_name:
            return
        # Confirm overwrite if name exists
        if set_name in sets_data[0]:
            dialog = Gtk.MessageDialog(
                transient_for=set_name_entry.get_toplevel(),
                flags=0,
                message_type=Gtk.MessageType.QUESTION,
                buttons=Gtk.ButtonsType.YES_NO,
                text=f'Overwrite set "{set_name}"?'
            )
            response = dialog.run()
            dialog.destroy()
            if response != Gtk.ResponseType.YES:
                set_name_entry.grab_focus()
                set_name_entry.select_region(0, -1)
                return
        all_layers = get_all_layers(image)
        id_set = {l.get_id() for l in selected}
        names = [l.get_name() for l in all_layers if l.get_id() in id_set]
        sets_data[0][set_name] = names
        save_sets(sets_data[0])
        refresh_sets_combo()
        set_name_entry.set_text('')

    def on_delete_set(widget):
        idx = sets_combo.get_active()
        if idx <= 0:
            return
        set_name = sets_combo.get_active_text()
        if set_name in sets_data[0]:
            del sets_data[0][set_name]
            save_sets(sets_data[0])
            refresh_sets_combo()

    def refresh_states_combo():
        states_combo.remove_all()
        states_combo.append_text('-- saved views --')
        for name in sorted(states_data[0].keys()):
            states_combo.append_text(name)
        states_combo.set_active(0)

    def on_save_state(widget):
        image = get_image()
        if not image:
            return
        state_name = state_name_entry.get_text().strip()
        if not state_name:
            return
        if state_name in states_data[0]:
            dialog = Gtk.MessageDialog(
                transient_for=state_name_entry.get_toplevel(),
                flags=0,
                message_type=Gtk.MessageType.QUESTION,
                buttons=Gtk.ButtonsType.YES_NO,
                text=f'Overwrite view "{state_name}"?'
            )
            response = dialog.run()
            dialog.destroy()
            if response != Gtk.ResponseType.YES:
                state_name_entry.grab_focus()
                state_name_entry.select_region(0, -1)
                return
        states_data[0][state_name] = capture_layers_state(image)
        save_states(states_data[0])
        refresh_states_combo()
        state_name_entry.set_text('')

    def on_restore_state(widget):
        image = get_image()
        if not image:
            return
        idx = states_combo.get_active()
        if idx <= 0:
            return
        state = states_data[0].get(states_combo.get_active_text())
        if state:
            apply_layers_state(image, state)

    def on_delete_state(widget):
        idx = states_combo.get_active()
        if idx <= 0:
            return
        state_name = states_combo.get_active_text()
        if state_name in states_data[0]:
            del states_data[0][state_name]
            save_states(states_data[0])
            refresh_states_combo()

    def on_context_changed(image=None):
        img = get_image()
        if not img:
            return
        active_drawables = img.get_selected_drawables() or drawables
        active = get_active_layer(img, active_drawables)
        selected_count = len([d for d in img.get_selected_drawables() if isinstance(d, Gimp.Layer)])
        has_sets = bool(sets_data[0])

        # Add Layers button context
        if active and is_group(active):
            add_above_btn.hide()
            add_below_btn.hide()
            add_in_btn.show()
        else:
            add_above_btn.show()
            add_below_btn.show()
            add_in_btn.hide()

        # Layer Sets enable/disable
        can_save = selected_count >= 2
        set_name_entry.set_sensitive(can_save)
        save_set_btn.set_sensitive(can_save)
        sets_combo.set_sensitive(has_sets)
        add_set_btn.set_sensitive(has_sets)
        delete_set_btn.set_sensitive(has_sets)

        # Layer View States enable/disable
        has_states = bool(states_data[0])
        states_combo.set_sensitive(has_states)
        restore_state_btn.set_sensitive(has_states)
        delete_state_btn.set_sensitive(has_states)

    def on_create_group(widget):
        image = get_image()
        if not image:
            return
        prefix = grp_prefix_entry.get_text().strip() or 'New Group'
        group_counter[0] = create_group_from_selected(
            image, prefix, group_counter[0], include_selected_check.get_active())

    def on_new_from_selected(widget):
        image = get_image()
        if not image:
            return
        new_layer_from_selected(image)

    al_frame, al_inner = make_frame('Add Layers')
    tab_layers.pack_start(al_frame, False, False, 0)
    add_blurb(al_inner, 'Add blank layers above, below, or inside the active layer/group.')

    add_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
    add_prefix_entry = Gtk.Entry()
    add_prefix_entry.set_text('new layer')
    add_prefix_entry.set_tooltip_text('Layer name prefix')
    add_prefix_entry.set_width_chars(12)
    add_count_spin = Gtk.SpinButton()
    add_count_spin.set_adjustment(Gtk.Adjustment(value=3, lower=1, upper=99, step_increment=1))
    add_count_spin.set_width_chars(3)
    add_above_btn = Gtk.Button(label='Above')
    add_above_btn.connect('clicked', lambda w: with_busy(w, lambda: on_add_layers(True)))
    add_below_btn = Gtk.Button(label='Below')
    add_below_btn.connect('clicked', lambda w: with_busy(w, lambda: on_add_layers(False)))
    add_in_btn = Gtk.Button(label='In Group')
    add_in_btn.connect('clicked', lambda w: with_busy(w, lambda: on_add_layers(True)))
    add_row.pack_start(add_prefix_entry, True,  True,  0)
    add_row.pack_start(add_count_spin,   False, False, 0)
    add_row.pack_start(add_above_btn,    False, False, 0)
    add_row.pack_start(add_below_btn,    False, False, 0)
    add_row.pack_start(add_in_btn,       False, False, 0)
    al_inner.pack_start(add_row, False, False, 0)

    cg_frame, cg_inner = make_frame('Create Group')
    tab_layers.pack_start(cg_frame, False, False, 0)
    add_blurb(cg_inner, 'Group the selected layers into a new group, or leave '
                         '"Include Selected Layers" off to create an empty group.')

    grp_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
    grp_prefix_entry = Gtk.Entry()
    grp_prefix_entry.set_text('New Group')
    grp_prefix_entry.set_tooltip_text('Group name prefix')
    grp_prefix_entry.set_width_chars(12)
    grp_prefix_entry.connect('activate', lambda w: with_busy(w, lambda: on_create_group(w)))
    create_grp_btn = Gtk.Button(label='Create Group')
    create_grp_btn.set_tooltip_text('Create a new group')
    create_grp_btn.connect('clicked', lambda w: with_busy(w, lambda: on_create_group(w)))
    grp_row.pack_start(grp_prefix_entry, True,  True,  0)
    grp_row.pack_start(create_grp_btn,   False, False, 0)
    cg_inner.pack_start(grp_row, False, False, 0)

    include_selected_check = Gtk.CheckButton(label='Include Selected Layers')
    include_selected_check.set_active(True)
    include_selected_check.set_tooltip_text('When creating a group, move the currently selected layers into it')
    cg_inner.pack_start(include_selected_check, False, False, 0)

    nfs_frame, nfs_inner = make_frame('New from Selected')
    tab_layers.pack_start(nfs_frame, False, False, 0)
    add_blurb(nfs_inner, 'Composite the currently selected layers/groups into one new '
                          'layer, like GIMP\'s New from Visible. Originals are left untouched.')

    new_from_sel_btn = Gtk.Button(label='New from Selected')
    new_from_sel_btn.set_tooltip_text(
        'Like New from Visible, but composites only the currently selected '
        'layers/groups into a new layer (originals are left untouched)')
    new_from_sel_btn.connect('clicked', lambda w: with_busy(w, lambda: on_new_from_selected(w)))
    nfs_inner.pack_start(new_from_sel_btn, False, False, 0)

    # ── Layer Sets frame ──────────────────────────────────────────────────────
    ls_frame, ls_inner = make_frame('Layer Sets')
    tab_sets.pack_start(ls_frame, False, False, 0)
    add_blurb(ls_inner, 'Save 2+ selected layers as a named set of layer names, then '
                         're-add blank layers with those names later.')

    save_set_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
    set_name_entry = Gtk.Entry()
    set_name_entry.set_placeholder_text('set name')
    set_name_entry.set_width_chars(12)
    set_name_entry.set_sensitive(False)
    set_name_entry.connect('activate', on_save_set)
    save_set_btn = Gtk.Button(label='Save as Set')
    save_set_btn.set_sensitive(False)
    save_set_btn.connect('clicked', on_save_set)
    save_set_row.pack_start(set_name_entry, True,  True,  0)
    save_set_row.pack_start(save_set_btn,   False, False, 0)
    ls_inner.pack_start(save_set_row, False, False, 0)

    saved_sets_label = Gtk.Label(label='Saved Sets:')
    saved_sets_label.set_xalign(0)
    saved_sets_label.set_margin_top(8)
    ls_inner.pack_start(saved_sets_label, False, False, 0)

    apply_set_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
    sets_combo = Gtk.ComboBoxText()
    sets_combo.set_sensitive(False)
    refresh_sets_combo()
    add_set_btn = Gtk.Button(label='Add')
    add_set_btn.set_sensitive(False)
    add_set_btn.set_tooltip_text('Add selected set at current layer position')
    add_set_btn.connect('clicked', lambda w: with_busy(w, lambda: on_add_from_set(w)))
    delete_set_btn = Gtk.Button(label='Delete Set')
    delete_set_btn.set_sensitive(False)
    delete_set_btn.connect('clicked', on_delete_set)
    apply_set_row.pack_start(sets_combo,     True,  True,  0)
    apply_set_row.pack_start(add_set_btn,    False, False, 0)
    apply_set_row.pack_start(delete_set_btn, False, False, 0)
    ls_inner.pack_start(apply_set_row, False, False, 0)

    # ── Layer View States frame ─────────────────────────────────────────────────
    vs_frame, vs_inner = make_frame('Layer View States')
    tab_sets.pack_start(vs_frame, False, False, 0)
    add_blurb(vs_inner, 'Save the visibility/lock/expanded state of every layer under '
                         'a name, then return to that exact view later.')

    save_state_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
    state_name_entry = Gtk.Entry()
    state_name_entry.set_placeholder_text('view name')
    state_name_entry.set_width_chars(12)
    state_name_entry.connect('activate', on_save_state)
    save_state_btn = Gtk.Button(label='Save Current View')
    save_state_btn.set_tooltip_text('Snapshot every layer\'s visibility/lock/expanded state under this name')
    save_state_btn.connect('clicked', on_save_state)
    save_state_row.pack_start(state_name_entry, True,  True,  0)
    save_state_row.pack_start(save_state_btn,   False, False, 0)
    vs_inner.pack_start(save_state_row, False, False, 0)

    saved_views_label = Gtk.Label(label='Saved Views:')
    saved_views_label.set_xalign(0)
    saved_views_label.set_margin_top(8)
    vs_inner.pack_start(saved_views_label, False, False, 0)

    apply_state_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
    states_combo = Gtk.ComboBoxText()
    states_combo.set_sensitive(False)
    refresh_states_combo()
    restore_state_btn = Gtk.Button(label='Restore')
    restore_state_btn.set_sensitive(False)
    restore_state_btn.set_tooltip_text('Apply the selected view to the current layers')
    restore_state_btn.connect('clicked', lambda w: with_busy(w, lambda: on_restore_state(w)))
    delete_state_btn = Gtk.Button(label='Delete View')
    delete_state_btn.set_sensitive(False)
    delete_state_btn.connect('clicked', on_delete_state)
    apply_state_row.pack_start(states_combo,      True,  True,  0)
    apply_state_row.pack_start(restore_state_btn, False, False, 0)
    apply_state_row.pack_start(delete_state_btn,  False, False, 0)
    vs_inner.pack_start(apply_state_row, False, False, 0)

    # ── Ignore frame ──────────────────────────────────────────────────────────
    ig_frame, ig_inner = make_frame('Ignore')
    tab_ignore.pack_start(ig_frame, False, False, 0)
    add_blurb(ig_inner, 'Ignored layers (and everything inside an ignored group) are '
                         'skipped by every Batch Ops action, regardless of scope.')

    # Connect a timer to poll active layer type and selection for context switching
    def poll_context():
        try:
            on_context_changed()
            return True
        except Exception:
            return False
    _poll_source = [GLib.timeout_add(500, poll_context)]
    box.connect('destroy', lambda w: GLib.source_remove(_poll_source[0]) if _poll_source[0] else None)

    ignore_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
    ignore_btn = Gtk.Button(label='Toggle Ignore on Active')
    ignore_btn.set_tooltip_text('Mark/unmark active layer to be skipped by all operations')
    ignore_btn.connect('clicked', on_toggle_ignore)
    clear_ignore_btn = Gtk.Button(label='Clear All Ignores')
    clear_ignore_btn.set_tooltip_text('Remove ignore mark from all layers')
    clear_ignore_btn.connect('clicked', lambda w: (lambda img: clear_all_ignores(img) if img else None)(get_image()))
    ignore_box.pack_start(ignore_btn, True, True, 0)
    ignore_box.pack_start(clear_ignore_btn, True, True, 0)
    ig_inner.pack_start(ignore_box, False, False, 0)

    box.show_all()
    return box

#------------------------------------------------------------------------------
# Procedure list
#------------------------------------------------------------------------------
PROCEDURES = [
    ('layer-manager-dialog', '<Image>/Layer/', 'Layer Manager...'),
]

#------------------------------------------------------------------------------
# Plugin class
#------------------------------------------------------------------------------
class MapsEdgeLayerManager(Gimp.PlugIn):
    __gtype_name__ = 'MapsEdgeLayerManager'

    def do_set_i18n(self, name):
        return False

    def do_query_procedures(self):
        return [p[0] for p in PROCEDURES]

    def do_create_procedure(self, name):
        defn = next(p for p in PROCEDURES if p[0] == name)
        _, menu_path, label = defn
        procedure = Gimp.ImageProcedure.new(
            self, name, Gimp.PDBProcType.PLUGIN,
            self.run, None)
        procedure.set_image_types('*')
        procedure.set_sensitivity_mask(
            Gimp.ProcedureSensitivityMask.DRAWABLE |
            Gimp.ProcedureSensitivityMask.DRAWABLES |
            Gimp.ProcedureSensitivityMask.NO_DRAWABLES)
        procedure.set_menu_label(label)
        procedure.add_menu_path(menu_path)
        procedure.set_documentation(label, label, name)
        procedure.set_attribution('Maps Edge Creative', 'Maps Edge Creative', '2026')
        return procedure

    def run(self, procedure, run_mode, image, drawables, config, run_data):
        name = procedure.get_name()
        active_drawables = list(drawables) if drawables else []
        if name in ('layer-manager-dialog',):
            # Singleton: find existing dialog by role and present it
            for win in Gtk.Window.list_toplevels():
                if win.get_role() == 'layer-manager' and win.get_visible():
                    win.present()
                    return procedure.new_return_values(Gimp.PDBStatusType.SUCCESS, GLib.Error())
            GimpUi.init('layer-manager')
            dialog = GimpUi.Dialog(title='Layer Manager', role='layer-manager',
                                   use_header_bar=False)
            dialog.add_button('_Close', Gtk.ResponseType.CLOSE)
            panel = create_panel(active_drawables)
            dialog.get_content_area().pack_start(panel, True, True, 0)
            dialog.show_all()
            dialog.run()
            dialog.destroy()
        elif name == 'layer-manager-toggle-ignore':
            toggle_ignore(image, active_drawables)
        elif name == 'layer-manager-clear-ignores':
            clear_all_ignores(image)
        elif name in OPS:
            layer_fn, op = OPS[name]
            apply_op(image, layer_fn(image, '', active_drawables), op)
        return procedure.new_return_values(Gimp.PDBStatusType.SUCCESS, GLib.Error())

Gimp.main(MapsEdgeLayerManager.__gtype__, sys.argv)
