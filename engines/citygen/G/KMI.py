import bpy;from .G import *
def _indented_layout(L,level):
	indentpx=16
	if level==0:level=0.0001 
	indent=level * indentpx / bpy.context.region.width
	split=L.split(factor=indent)
	col=split.column()
	col=split.column()
	return col
def draw_entry(display_keymaps,entry,col,level=0):
	idname,spaceid,regionid,children=entry
	for km,kc in display_keymaps:
		if km.name==idname and km.space_type==spaceid and km.region_type==regionid:
			draw_km(display_keymaps,kc,km,children,col,level)
def draw_km(display_keymaps,kc,km,children,L,level):
	km=km.active()
	L.context_pointer_set("keymap",km)
	col=_indented_layout(L,level)
	R=col.row(align=True)
	R.prop(km,"show_expanded_children",text="",emboss=False)
	GL(R,km.name)
	if km.is_user_modified or km.is_modal:
		subrow=R.row()
		subrow.alignment='RIGHT'
		if km.is_user_modified:GO(subrow,"preferences.keymap_restore",text="Restore")
		if km.is_modal:subrow.label(text="",icon='LINKED')
		del subrow
	if km.show_expanded_children:
		if children:
			subcol=_indented_layout(col,level + 1)
			subrow=subcol.row(align=True)
			subrow.prop(km,"show_expanded_items",text="",emboss=False)
			GL(subrow,km.name,translate=False)
		else:
			km.show_expanded_items=True
		if km.show_expanded_items:
			kmi_level=level + 3 if children else level + 1
			for kmi in km.keymap_items:draw_kmi(display_keymaps,kc,km,kmi,col,kmi_level)
			subcol=_indented_layout(col,kmi_level)
			subcol=subcol.split(factor=0.2).column()
			GO(subcol,"preferences.keyitem_add",text="Add New",icon='ADD')
			col.separator()
		if children:
			for entry in children:
				draw_entry(display_keymaps,entry,col,level + 1)
		col.separator()
def draw_kmi(display_keymaps,kc,km,kmi,L,level):
	map_type=kmi.map_type
	col=_indented_layout(L,level)
	if kmi.show_expanded:
		col=col.column(align=True)
		B=col.box()
	else:
		B=col.column()
	split=B.split()
	R=split.row(align=True)
	R.prop(kmi,"show_expanded",text="",emboss=False)
	R.prop(kmi,"active",text="",emboss=False)
	if km.is_modal:
		R.separator()
		R.prop(kmi,"propvalue",text="")
	else:
		GL(R,kmi.name)
	R=split.row()
	R.prop(kmi,"map_type",text="")
	if map_type=='KEYBOARD':R.prop(kmi,"type",text="",full_event=True)
	elif map_type=='MOUSE':R.prop(kmi,"type",text="",full_event=True)
	elif map_type=='NDOF':R.prop(kmi,"type",text="",full_event=True)
	elif map_type=='TWEAK':subrow=R.row();subrow.prop(kmi,"type",text="");subrow.prop(kmi,"value",text="")
	elif map_type=='TIMER':R.prop(kmi,"type",text="")
	else:R.label()
	if (not kmi.is_user_defined) and kmi.is_user_modified:R.operator("preferences.keyitem_restore",text="",icon='BACK').item_id=kmi.id
	else:R.operator("preferences.keyitem_remove",text="",icon=('TRACKING_CLEAR_BACKWARDS' if kmi.is_user_defined else 'X')).item_id=kmi.id
	if kmi.show_expanded:
		B=col.box()
		split=B.split(factor=0.4)
		sub=split.row()
		if km.is_modal:sub.prop(kmi,"propvalue",text="")
		else:sub.prop(kmi,"idname",text="")
		if map_type not in {'TEXTINPUT','TIMER'}:
			sub=split.column()
			subrow=sub.row(align=True)
			if map_type=='KEYBOARD':
				subrow.prop(kmi,"type",text="",event=True)
				subrow.prop(kmi,"value",text="")
				subrow_repeat=subrow.row(align=True)
				subrow_repeat.active=kmi.value in {'ANY','PRESS'}
				GP(subrow_repeat,kmi,"repeat",text="Repeat")
			elif map_type in {'MOUSE','NDOF'}:
				subrow.prop(kmi,"type",text="")
				subrow.prop(kmi,"value",text="")
			if map_type in {'KEYBOARD','MOUSE'} and kmi.value=='CLICK_DRAG':
				subrow=sub.row()
				GP(subrow,kmi,"direction")
			subrow=sub.row()
			subrow.scale_x=0.75
			GP(subrow,kmi,"any",toggle=True)
			GP(subrow,kmi,"shift_ui",toggle=True)
			GP(subrow,kmi,"ctrl_ui",toggle=True)
			GP(subrow,kmi,"alt_ui",toggle=True)
			GP(subrow,kmi,"oskey_ui",text="Cmd",toggle=True)
			subrow.prop(kmi,"key_modifier",text="",event=True)
		B.template_keymap_item_properties(kmi)
		if not km.is_modal:
			kmm=kc.keymaps.find_modal(kmi.idname)
			if kmm:
				draw_km(display_keymaps,kc,kmm,None,L,level + 1)
				L.context_pointer_set("keymap",km)
_EVENT_TYPES=set()
_EVENT_TYPE_MAP={}
_EVENT_TYPE_MAP_EXTRA={}
def draw_filtered(display_keymaps,filter_type,filter_text,L):
	if filter_type=='NAME':
		def filter_func(kmi):
			return (filter_text in kmi.idname.lower() or filter_text in kmi.name.lower())
	else:
		if not _EVENT_TYPES:
			enum=bpy.types.Event.bl_rna.properties["type"].enum_items
			_EVENT_TYPES.update(enum.keys())
			_EVENT_TYPE_MAP.update({item.name.replace(" ","_").upper(): key
									for key,item in enum.items()})
			del enum
			_EVENT_TYPE_MAP_EXTRA.update({"`": 'ACCENT_GRAVE',
				"*": 'NUMPAD_ASTERIX',
				"/": 'NUMPAD_SLASH',
				'+': 'NUMPAD_PLUS',
				"-": 'NUMPAD_MINUS',
				".": 'NUMPAD_PERIOD',
				"'": 'QUOTE',
				"RMB": 'RIGHTMOUSE',
				"LMB": 'LEFTMOUSE',
				"MMB": 'MIDDLEMOUSE',})
			_EVENT_TYPE_MAP_EXTRA.update({"%d" % i: "NUMPAD_%d" % i for i in range(10)})
		filter_text_split=filter_text.strip()
		filter_text_split=filter_text.split()
		key_mod={"ctrl": "ctrl",
			"alt": "alt",
			"shift": "shift",
			"cmd": "oskey",
			"oskey": "oskey",
			"any": "any",}
		kmi_test_dict={}
		kmi_test_type=[]
		for kk,kv in key_mod.items():
			if kk in filter_text_split:
				filter_text_split.remove(kk)
				kmi_test_dict[kv]={True}
		def kmi_type_set_from_string(kmi_type):
			kmi_type=kmi_type.upper()
			kmi_type_set=set()
			if kmi_type in _EVENT_TYPES:kmi_type_set.add(kmi_type)
			if not kmi_type_set or len(kmi_type) > 1:
				for event_type_map in (_EVENT_TYPE_MAP,_EVENT_TYPE_MAP_EXTRA):
					kmi_type_test=event_type_map.get(kmi_type)
					if kmi_type_test is not None:
						kmi_type_set.add(kmi_type_test)
					else:
						for k,v in event_type_map.items():
							if (kmi_type in k) or (kmi_type in v):
								kmi_type_set.add(v)
			return kmi_type_set
		for i,kmi_type in enumerate(filter_text_split):
			kmi_type_set=kmi_type_set_from_string(kmi_type)
			if not kmi_type_set:return False
			kmi_test_type.append(kmi_type_set)
		kmi_test_type.sort(key=lambda kmi_type_set: len(kmi_type_set))
		def filter_func(kmi):
			for kk,ki in kmi_test_dict.items():
				val=getattr(kmi,kk)
				if val not in ki:
					return False
			for ki in kmi_test_type:
				val=kmi.type
				if val=='NONE' or val not in ki:
					val=kmi.key_modifier
					if not (val=='NONE' or val not in ki):continue
					return False
			return True
	for km,kc in display_keymaps:
		km=km.active()
		L.context_pointer_set("keymap",km)
		filtered_items=[kmi for kmi in km.keymap_items if filter_func(kmi)]
		if filtered_items:
			col=L.column()
			R=col.row()
			GL(R,km.name,icon='DOT')
			R.label()
			R.label()
			if km.is_user_modified:GO(R,"preferences.keymap_restore",text="Restore")
			else:R.label()
			for kmi in filtered_items:
				draw_kmi(display_keymaps,kc,km,kmi,col,1)
	return True
def draw_hierarchy(display_keymaps,L):
	from bl_keymap_utils import keymap_hierarchy
	for entry in keymap_hierarchy.generate():draw_entry(display_keymaps,entry,L)
def draw_keymaps(context,L):
	from bl_keymap_utils.io import keyconfig_merge
	wm=context.window_manager
	kc_user=wm.keyconfigs.user
	kc_active=wm.keyconfigs.active
	spref=context.space_data
	text=bpy.path.display_name(kc_active.name,has_ext=False)
	if not text:text="Blender (default)"
	split=L.split(factor=0.6)
	R=split.row()
	rowsub=R.row(align=True)
	GM(rowsub,"USERPREF_MT_keyconfigs",text=text)
	rowsub.operator("wm.keyconfig_preset_add",text="",icon='ADD')
	rowsub.operator("wm.keyconfig_preset_add",text="",icon='REMOVE').remove_active=True
	rowsub=split.row(align=True)
	GO(rowsub,"preferences.keyconfig_import",text="Import...",icon='IMPORT')
	GO(rowsub,"preferences.keyconfig_export",text="Export...",icon='EXPORT')
	R=L.row()
	col=L.column()
	rowsub=R.split(factor=0.4,align=True)
	L.separator()
	display_keymaps=keyconfig_merge(kc_user,kc_user)
	filter_type=spref.filter_type
	filter_text=spref.filter_text.strip()
	if filter_text:
		filter_text=filter_text.lower()
		ok=draw_filtered(display_keymaps,filter_type,filter_text,L)
	else:
		draw_hierarchy(display_keymaps,L)
		ok=True
	rowsubsub=rowsub.row(align=True)
	GE(rowsubsub,spref,"filter_type")
	rowsubsub=rowsub.row(align=True)
	if not ok:rowsubsub.alert=True
	rowsubsub.prop(spref,"filter_text",text="",icon='VIEWZOOM')
	if not filter_text:
		kc_prefs=kc_active.preferences
		if kc_prefs is not None:
			B=col.box()
			R=B.row(align=True)
			pref=context.preferences
			keymappref=pref.keymap
			show_ui_keyconfig=keymappref.show_ui_keyconfig
			R.prop(keymappref,"show_ui_keyconfig",text="",icon='DISCLOSURE_TRI_DOWN' if show_ui_keyconfig else 'DISCLOSURE_TRI_RIGHT',emboss=False,)
			GL(R,"Preferences")
			if show_ui_keyconfig:
				try:
					kc_prefs.draw(B)
				except BaseException:
					import traceback
					traceback.print_exc()
			del B
		del kc_prefs
