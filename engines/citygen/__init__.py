import bpy,os;from .G import *
bl_info={"name": "🏠️ 城市创建 (The City Generator)","blender": (4,2,0),"category": "Object","description": "用于生成城市的附加组件","author":"Andreas Dürr 汉化：GJJ","version": (2,4,0),"location": "View3D > Sidebar > City Generator",}
ADDON_DIR=os.path.dirname(os.path.abspath(__file__))
BLEND_FILE="City_Generator2.0.blend"
def append_data(directory,filename):
	path=os.path.join(ADDON_DIR,BLEND_FILE,directory)
	bpy.ops.wm.append(directory=path,filename=filename,autoselect=True)
def get_or_create_attribute(mesh,name,attr_type,domain):
	if name not in mesh.attributes:
		mesh.attributes.new(name=name,type=attr_type,domain=domain)
	return mesh.attributes[name]
def find_layer_collection(layer_collection,collection_name):
	if layer_collection.name==collection_name:
		return layer_collection
	for child in layer_collection.children:
		result=find_layer_collection(child,collection_name)
		if result:
			return result
	return None
class CG_OT_Import_Node_Group(bpy.types.Operator):
	bl_idname='cg.import_node_group';bl_label=g('Import Node Group');bl_description="导入城市生成器节点组";bl_options={'PRESET','UNDO'}
	def execute(self,context):
		node_group_name='City_Generator_2.0'
		city_object_name='City_Generator_2.0_Object'
		if city_object_name not in bpy.data.objects:
			append_data("Object",city_object_name)
			GR(self,'INFO',f"'{city_object_name}' object imported successfully.")
		else:
			GR(self,'INFO',f"'{city_object_name}' object already exists.")
		if node_group_name not in bpy.data.node_groups:
			append_data("NodeTree",node_group_name)
			GR(self,'INFO',f"'{node_group_name}' node group imported successfully.")
		else:
			GR(self,'INFO',f"'{node_group_name}' node group already exists.")
		assets_collection_name='City_Gen_2.0_Assets'
		layer_collection=find_layer_collection(context.view_layer.layer_collection,assets_collection_name)
		if layer_collection:
			layer_collection.exclude=True
			context.view_layer.update()
		else:
			GR(self,'WARNING',f"Layer collection '{assets_collection_name}' not found.")
		return {'FINISHED'}
class CG_OT_Apply_Node_Group(bpy.types.Operator):
	bl_idname='cg.apply_node_group';bl_label=g('Apply Node Group');bl_description="应用城市生成器节点组应用于活动对象";bl_options={'PRESET','UNDO'}
	@classmethod
	def poll(cls,context):
		return context.mode=='OBJECT' and context.active_object and context.active_object.type=='MESH'
	def execute(self,context):
		node_group_name='City_Generator_2.0'
		obj=context.active_object
		if node_group_name not in bpy.data.node_groups:
			append_data("NodeTree",node_group_name)
		if node_group_name not in obj.modifiers:
			mod=obj.modifiers.new(type='NODES',name=node_group_name)
			mod.node_group=bpy.data.node_groups.get(node_group_name)
		else:
			GR(self,'WARNING',f"'{node_group_name}' modifier already exists on the active object!")
		assets_collection_name='City_Gen_2.0_Assets'
		layer_collection=find_layer_collection(context.view_layer.layer_collection,assets_collection_name)
		if layer_collection:
			layer_collection.exclude=True
			context.view_layer.update()
			GR(self,'INFO',f"Collection '{assets_collection_name}' visibility updated.")
		else:
			GR(self,'WARNING',f"Layer collection '{assets_collection_name}' not found.")
		return {'FINISHED'}
class CG_PT_Main_Panel(bpy.types.Panel):
	bl_idname="CG_PT_main_panel";bl_label="";bl_space_type='VIEW_3D';bl_region_type='UI';bl_category=TB;bl_parent_id="MESH_CHECK_GPU_EDTION_PT_M"
	def draw_header(S,_):GL(S.layout,"Import City Generator")
	def draw(self,context):
		layout=self.layout
		box=layout.box()
		row=box.row()
		row.scale_y=2.0
		GO(row,"cg.import_node_group",text="Import City Generator",icon='IMPORT')
		row=box.row()
		row.scale_y=2.0
		GO(row,"cg.apply_node_group",text="Apply Node Group",icon='NODETREE')
class CG_Setting_Panel(bpy.types.Panel):
	bl_idname="CG_Setting_panel";bl_label="";bl_space_type='VIEW_3D';bl_region_type='UI';bl_category=TB;bl_parent_id="MESH_CHECK_GPU_EDTION_PT_M"
	def draw_header(S,_):GL(S.layout,"City Generator Settings")
	def draw(self,context):
		layout=self.layout
class CG_OT_Duplicate_Object(bpy.types.Operator):
	bl_idname="cg.duplicate_object";bl_label=g("Duplicate Object with Modifier");bl_description="重复具有相同几何节点修改器的对象，并将其重命名为“CityGen Buildings”'";bl_options={'REGISTER','UNDO'}
	def execute(self,context):
		obj=context.object
		if obj and obj.modifiers:
			geo_mod=obj.modifiers.get("City_Generator_2.0")
			if geo_mod:
				obj.modifiers["City_Generator_2.0"]["Socket_163"]=True
				bpy.ops.object.duplicate()
				duplicate=context.object
				duplicate.name="CityGen Buildings"
				bpy.ops.object.mode_set(mode='OBJECT')
				bpy.ops.object.modifier_apply(modifier=geo_mod.name)
				new_mod=duplicate.modifiers.new(name="City_Generator_2.0",type="NODES")
				new_mod.node_group=geo_mod.node_group
				for prop in geo_mod.keys():
					if prop not in {"rna_type","name","type","node_group"}:
						new_mod[prop]=geo_mod[prop]
				geo_mod["Socket_163"]=False
				geo_mod["Socket_142"]=False
				new_mod["Socket_163"]=False
				new_mod["Socket_145"]=True
				geo_mod.show_viewport=False
				bpy.context.view_layer.update()
				geo_mod.show_viewport=True
				bpy.context.view_layer.update()
				GR(self,'INFO',"Object duplicated and modifier re-added successfully!")
				return {'FINISHED'}
			else:
				GR(self,'WARNING',"The object does not have a 'City_Generator_2.0' modifier.")
				return {'CANCELLED'}
		else:
			GR(self,'WARNING',"No active object or modifiers found.")
			return {'CANCELLED'}
class MESH_OT_SetLowPolyAttribute(bpy.types.Operator):
	bl_idname="mesh.set_low_poly_attribute";bl_label=g("Set Low Poly")
	value: bpy.props.IntProperty()
	def execute(self,context):
		if context.object.mode=='EDIT' and context.object.type=='MESH':
			bpy.ops.object.mode_set(mode='OBJECT')
			mesh=context.object.data
			for poly in mesh.polygons:
				if poly.select:
					if "low poly" not in mesh.attributes:
						mesh.attributes.new(name="low poly",type='INT',domain='FACE')
					mesh.attributes["low poly"].data[poly.index].value=self.value
			bpy.ops.object.mode_set(mode='EDIT')
		return {'FINISHED'}
class CG_General_Setting_Panel(bpy.types.Panel):
	bl_idname="CG_General_Setting_Panel";bl_label="";bl_space_type='VIEW_3D';bl_region_type='UI';bl_category=TB;bl_parent_id='CG_Setting_panel';bl_options={'DEFAULT_CLOSED'}
	def draw_header(S,_):GL(S.layout,"General Settings")
	def draw(self,context):
		layout=self.layout
		obj=context.object
		if obj and obj.modifiers:
			mod=obj.modifiers.get("City_Generator_2.0")
			if mod:
				box=layout.box()
				GP(box,mod,'["Socket_8"]',text="Layout Edit Mode")
				GL(box,"Activated Elements")
				GP(box,mod,'["Socket_142"]',text="Buildings")
				GP(box,mod,'["Socket_143"]',text="Streets")
				GP(box,mod,'["Socket_144"]',text="Traffic")
				row=box.row()
				row.scale_y=2.0
				GO(row,"cg.duplicate_object",text="Seperate Buildings for more controll",icon='DUPLICATE')
				row=box.row()
				row.scale_y=1.5
				GO(row,"mesh.set_low_poly_attribute",text="Assign Low Poly",icon='FACESEL').value=1
				GO(row,"mesh.set_low_poly_attribute",text="Remove Low Poly",icon='FACESEL').value=0
				row=box.row()
				GP(box,mod,'["Socket_165"]',text="Realize Instances")
				GP(box,mod,'["Socket_187"]',text="Real Mesh")
				GP(box,mod,'["Socket_188"]',text="Instances")
		else:
			GL(layout,"No active object selected.",icon='ERROR')
class CG_Street_Setting_Panel(bpy.types.Panel):
	bl_idname="CG_Street_Setting_Panel";bl_label="";bl_space_type='VIEW_3D';bl_region_type='UI';bl_category=TB;bl_parent_id='CG_Setting_panel';bl_options={'DEFAULT_CLOSED'}
	def draw_header(S,_):GL(S.layout,"Street Settings")
	def draw(self,context):
		layout=self.layout
		obj=context.object
		if obj and obj.modifiers:
			mod=obj.modifiers.get("City_Generator_2.0")
			if mod:
				box=layout.box()
				GP(box,mod,'["Socket_9"]',text="Street Width")
				GP(box,mod,'["Socket_12"]',text="Lane Amount")
				GP(box,mod,'["Socket_16"]',text="Side Walk Scale")
				GP(box,mod,'["Socket_20"]',text="Parking Lanes Probability")
				GP(box,mod,'["Socket_21"]',text="Seed")
		else:
			GL(layout,"No active object selected.",icon='ERROR')
class MESH_OT_AddParkAttribute(bpy.types.Operator):
	bl_idname="mesh.add_park_attribute";bl_label=g("Add Park")
	value: bpy.props.IntProperty()
	def execute(self,context):
		if context.object.mode=='EDIT' and context.object.type=='MESH':
			bpy.ops.object.mode_set(mode='OBJECT')
			mesh=context.object.data
			for poly in mesh.polygons:
				if poly.select:
					if "assign Park" not in mesh.attributes:
						mesh.attributes.new(name="assign Park",type='INT',domain='FACE')
					mesh.attributes["assign Park"].data[poly.index].value=self.value
			bpy.ops.object.mode_set(mode='EDIT')
		return {'FINISHED'}
class CG_Park_Setting_Panel(bpy.types.Panel):
	bl_idname="CG_Park_Setting_Panel";bl_label="";bl_space_type='VIEW_3D';bl_region_type='UI';bl_category=TB;bl_parent_id='CG_Street_Setting_Panel';bl_options={'DEFAULT_CLOSED'}
	def draw_header(S,_):GL(S.layout,"Park Settings")
	def draw(self,context):
		layout=self.layout
		obj=context.object
		if obj and obj.modifiers:
			mod=obj.modifiers.get("City_Generator_2.0")
			if mod:
				box=layout.box()
				box.scale_y=1.5
				row=box.row()
				GO(row,"mesh.add_park_attribute",text="Add Park",icon='FACESEL').value=1
				GO(row,"mesh.add_park_attribute",text="Remove Park",icon='FACESEL').value=0
				box=layout.box()
				GP(box,mod,'["Socket_154"]',text="Path Subdivision")
				GP(box,mod,'["Socket_155"]',text="Path Seed")
				GP(box,mod,'["Socket_156"]',text="Path Iterations")
				GP(box,mod,'["Socket_157"]',text="Path Radius")
				GP(box,mod,'["Socket_158"]',text="Tree Distance Min")
				GP(box,mod,'["Socket_159"]',text="Tree Density Factor")
				GP(box,mod,'["Socket_160"]',text="Tree Seed")
				GP(box,mod,'["Socket_161"]',text="Min Scale")
				GP(box,mod,'["Socket_162"]',text="Max Scale")
		else:
			GL(layout,"No active object selected.",icon='ERROR')
class MESH_OT_Add_Intersection_Grid(bpy.types.Operator):
	bl_idname="mesh.set_intersection_grid";bl_label=g("Set Intersection Grid")
	value: bpy.props.IntProperty()
	def execute(self,context):
		obj=context.object
		if obj.mode=='EDIT' and obj.type=='MESH':
			bpy.ops.object.mode_set(mode='OBJECT')
			mesh=obj.data
			for vert in mesh.vertices:
				if vert.select:
					if "add intersection grid" not in mesh.attributes:
						mesh.attributes.new(name="add intersection grid",type='INT',domain='POINT')
					mesh.attributes["add intersection grid"].data[vert.index].value=self.value
			bpy.ops.object.mode_set(mode='EDIT')
		return {'FINISHED'}
class MESH_OT_Delete_CrossWalk(bpy.types.Operator):
	bl_idname="mesh.delete_crosswalk";bl_label=g("delete crosswalk")
	value: bpy.props.IntProperty()
	def execute(self,context):
		obj=context.object
		if obj.mode=='EDIT' and obj.type=='MESH':
			bpy.ops.object.mode_set(mode='OBJECT')
			mesh=obj.data
			for vert in mesh.vertices:
				if vert.select:
					if "delete cross walk" not in mesh.attributes:
						mesh.attributes.new(name="delete cross walk",type='INT',domain='POINT')
					mesh.attributes["delete cross walk"].data[vert.index].value=self.value
			bpy.ops.object.mode_set(mode='EDIT')
		return {'FINISHED'}
class MESH_OT_Add_Bus_Lane(bpy.types.Operator):
	bl_idname="mesh.add_bus_lane";bl_label=g("Add Bus Lane")
	value: bpy.props.IntProperty()
	def execute(self,context):
		obj=context.object
		if obj.mode=='EDIT' and obj.type=='MESH':
			bpy.ops.object.mode_set(mode='OBJECT')
			mesh=obj.data
			for edge in mesh.edges:
				if edge.select:
					if "add bus lane" not in mesh.attributes:
						mesh.attributes.new(name="add bus lane",type='INT',domain='EDGE')
					mesh.attributes["add bus lane"].data[edge.index].value=self.value
			bpy.ops.object.mode_set(mode='EDIT')
		return {'FINISHED'}
class MESH_OT_delete_Trees_Edge(bpy.types.Operator):
	bl_idname="mesh.delete_trees_from_edge";bl_label=g("Delete Trees from Edge")
	value: bpy.props.IntProperty()
	def execute(self,context):
		obj=context.object
		if obj.mode=='EDIT' and obj.type=='MESH':
			bpy.ops.object.mode_set(mode='OBJECT')
			mesh=obj.data
			for edge in mesh.edges:
				if edge.select:
					if "delete Trees from Edge" not in mesh.attributes:
						mesh.attributes.new(name="delete Trees from Edge",type='INT',domain='EDGE')
					mesh.attributes["delete Trees from Edge"].data[edge.index].value=self.value
			bpy.ops.object.mode_set(mode='EDIT')
		return {'FINISHED'}
class CG_Street_Adv_Setting_Panel(bpy.types.Panel):
	bl_idname="CG_Street_Adv_Setting_Panel";bl_label="";bl_space_type='VIEW_3D';bl_region_type='UI';bl_category=TB;bl_parent_id='CG_Street_Setting_Panel';bl_options={'DEFAULT_CLOSED'}
	def draw_header(S,_):GL(S.layout,"Advanced Settings")
	def draw(self,context):
		layout=self.layout
		obj=context.object
		if obj and obj.modifiers:
			mod=obj.modifiers.get("City_Generator_2.0")
			if mod:
				box=layout.box()
		GP(box,mod,'["Socket_22"]',text="Corner Radius")
		GP(box,mod,'["Socket_23"]',text="Sidewalk Height")
		GP(box,mod,'["Socket_24"]',text="Curb Width")
		GP(box,mod,'["Socket_25"]',text="Curb Height")
		row=box.row()
		row.prop_search(mod,'["Socket_26"]',bpy.data,"collections",text=g("Decal Collection"),icon='OUTLINER_COLLECTION')
		GP(box,mod,'["Socket_27"]',text="Decal Distance Min")
		GL(box,"Tree Settings")
		row=box.row()
		row.prop_search(mod,'["Socket_166"]',bpy.data,"collections",text=g("Tree Collection"),icon='OUTLINER_COLLECTION')
		GP(box,mod,'["Socket_169"]',text="Tree Corner Distance")
		GP(box,mod,'["Socket_170"]',text="Tree Position")
		GP(box,mod,'["Socket_185"]',text="Tree Random Face Probability")
		GP(box,mod,'["Socket_186"]',text="Seed")
		GP(box,mod,'["Socket_167"]',text="Tree Random Edge Probability")
		GP(box,mod,'["Socket_168"]',text="Seed")
		row=box.row()
		row.scale_y=1.5
		GO(row,"mesh.delete_trees_from_edge",text="Delete Trees from Edge",icon='EDGESEL').value=1
		GO(row,"mesh.delete_trees_from_edge",text="Add Trees to Edge",icon='EDGESEL').value=0
		GP(box,mod,'["Socket_171"]',text="Tree Distance")
		GP(box,mod,'["Socket_172"]',text="Delete Tree Probability")
		GP(box,mod,'["Socket_173"]',text="Seed")
		GP(box,mod,'["Socket_182"]',text="Tree Min Scale")
		GP(box,mod,'["Socket_183"]',text="Tree Max Scale")
		GP(box,mod,'["Socket_184"]',text="Seed")
		GL(box,"Crosswalk Settings")
		row=box.row()
		row.scale_y=1.5
		GO(row,"mesh.delete_crosswalk",text="Remove Crosswalk",icon='VERTEXSEL').value=1
		GO(row,"mesh.delete_crosswalk",text="Add Crosswalk",icon='VERTEXSEL').value=0
		row=box.row()
		GL(row,"Crosswalk Material: ",icon='MATERIAL')
		row.prop_search(mod,'["Socket_29"]',bpy.data,"materials",text=g(""))
		GP(box,mod,'["Socket_30"]',text="Crosswalk Length")
		GP(box,mod,'["Socket_31"]',text="Crosswalk Width")
		GP(box,mod,'["Socket_32"]',text="Crosswalk Width Scale")
		GL(box,"Lane Settings")
		row=box.row()
		row.scale_y=1.5
		GO(row,"mesh.add_bus_lane",text="Add Bus Lane",icon='EDGESEL').value=1
		GO(row,"mesh.add_bus_lane",text="Remove Bus Lane",icon='EDGESEL').value=0
		GP(box,mod,'["Socket_35"]',text="Lane Distance")
		GP(box,mod,'["Socket_36"]',text="Marking Radius")
		GP(box,mod,'["Socket_37"]',text="Dashed Lines Probability")
		GP(box,mod,'["Socket_38"]',text="Dashed Lines Seed")
		GP(box,mod,'["Socket_39"]',text="Dashed Lines Length")
		GP(box,mod,'["Socket_40"]',text="Stop Line Width")
		row=box.row()
		row.prop_search(mod,'["Socket_41"]',bpy.data,"collections",text=g(""),icon='OUTLINER_COLLECTION')
		row=box.row()
		GL(row,"Select Material: ",icon='MATERIAL')
		row.prop_search(mod,'["Socket_42"]',bpy.data,"materials",text=g(""))
		row=box.row()
		GL(box,"Side Lanes")
		GP(box,mod,'["Socket_44"]',text="Side Lanes Min")
		GP(box,mod,'["Socket_45"]',text="Side Lanes Max")
		GP(box,mod,'["Socket_46"]',text="Seed")
		GP(box,mod,'["Socket_47"]',text="Diagonal Lines Distance")
		GL(box,"Bike Lanes")
		GP(box,mod,'["Socket_48"]',text="Bike Lane Probability")
		GP(box,mod,'["Socket_49"]',text="Bike Lane Seed")
		row=box.row()
		GL(row,"Bike Lane Material:",icon='MATERIAL')
		row.prop_search(mod,'["Socket_50"]',bpy.data,"materials",text=g(""))
		GP(box,mod,'["Socket_49"]',text="Bike Lane Seed")
		GL(box,"Parking Cars Settings")
		GP(box,mod,'["Socket_51"]',text="Parking Cars Distance")
		GP(box,mod,'["Socket_52"]',text="Delete Cars Probability")
		GP(box,mod,'["Socket_53"]',text="Delete Cars Seed")
		GL(box,"Intersection Grid Settings")
		row=box.row()
		row.scale_y=1.5
		GO(row,"mesh.set_intersection_grid",text="Add Intersection Grid",icon='VERTEXSEL').value=1
		GO(row,"mesh.set_intersection_grid",text="Remove Intersection Grid",icon='VERTEXSEL').value=0
		row=box.row()
		GL(row,"Intersection Grid Material:",icon='MATERIAL')
		row.prop_search(mod,'["Socket_54"]',bpy.data,"materials",text=g(""))
		GP(box,mod,'["Socket_55"]',text="Intersection Grid Additional Radius")
		GP(box,mod,'["Socket_56"]',text="Intersection Grid SubDiv Level")
		GL(box,"Side Walk Settings")
		row=box.row()
		GL(row,"Side Walk Material:",icon='MATERIAL')
		row.prop_search(mod,'["Socket_59"]',bpy.data,"materials",text=g(""))
		GP(box,mod,'["Socket_60"]',text="UV Scalel")
		row=box.row()
		row=box.row()
		GL(box,"Street Light Settings")
		row=box.row()
		row=box.row()
		row=box.row()
		row.prop_search(mod,'["Socket_62"]',bpy.data,"collections",text=g("Street Light Collection"),icon='OUTLINER_COLLECTION')
		GP(box,mod,'["Socket_63"]',text="Spot Light")
		GP(box,mod,'["Socket_64"]',text="Street Lights")
		GP(box,mod,'["Socket_65"]',text="Cycles Optimised Street Lighting")
		GP(box,mod,'["Socket_66"]',text="Street Lights Corner Distance")
		GP(box,mod,'["Socket_67"]',text="Street Lights Distance")
		GP(box,mod,'["Socket_68"]',text="Street Lights Placement")
		row=box.row()
		row=box.row()
		GL(box,"Sidewalk Assets")
		row=box.row()
		row=box.row()
		row.prop_search(mod,'["Socket_69"]',bpy.data,"collections",text=g("Side Walk Assets"),icon='OUTLINER_COLLECTION')
		row=box.row()
		row.prop_search(mod,'["Socket_70"]',bpy.data,"collections",text=g("Secondary Side Walk Assets"),icon='OUTLINER_COLLECTION')
		GP(box,mod,'["Socket_71"]',text="Use Secondary Assets")
		GP(box,mod,'["Socket_72"]',text="Probability")
		GP(box,mod,'["Socket_73"]',text="Asset Distance")
		GP(box,mod,'["Socket_74"]',text="Edge Selection")
		GL(box,"Railings")
		row=box.row()
		row.prop_search(mod,'["Socket_75"]',bpy.data,"collections",text=g(""),icon='OUTLINER_COLLECTION')
		row=box.row()
		GP(box,mod,'["Socket_76"]',text="Corner Distance")
		GP(box,mod,'["Socket_77"]',text="Length")
		GP(box,mod,'["Socket_78"]',text="Edge Selection")
		GP(box,mod,'["Socket_79"]',text="Seed")
		GP(box,mod,'["Socket_80"]',text="Delete Elements")
		GP(box,mod,'["Socket_81"]',text="Seed")
		GL(box,"Traffic Light Settings")
		row=box.row()
		row.prop_search(mod,'["Socket_82"]',bpy.data,"collections",text=g("Traffic Light Collection"),icon='OUTLINER_COLLECTION')
		row=box.row()
		GP(box,mod,'["Socket_83"]',text="Instance Probability")
		GP(box,mod,'["Socket_84"]',text="Seed")
		GP(box,mod,'["Socket_85"]',text="Corner Placement")
class CG_Traffic_Sim_Panel(bpy.types.Panel):
	bl_idname="CG_Traffic_Sim_Panel";bl_label="";bl_space_type='VIEW_3D';bl_region_type='UI';bl_category=TB;bl_parent_id='CG_Setting_panel';bl_options={'DEFAULT_CLOSED'}
	def draw_header(S,_):GL(S.layout,"Traffic Simulation")
	def draw(self,context):
		layout=self.layout
		obj=context.object
		if obj and obj.modifiers:
			mod=obj.modifiers.get("City_Generator_2.0")
			if mod:
				box=layout.box()
		GO(box,"object.simulation_nodes_cache_calculate_to_frame",text="Calculate to Frame").selected=True
		GO(box,"object.simulation_nodes_cache_bake",text="Bake Simulation").selected=True
		GO(box,"object.simulation_nodes_cache_delete",text="Delete Bake")
		GL(box,"Traffic Paths")
		GP(box,mod,'["Socket_89"]',text="Show Paths")
		GP(box,mod,'["Socket_90"]',text="Path Amount")
		GP(box,mod,'["Socket_91"]',text="Seed")
		GL(box,"Car distribution")
		GP(box,mod,'["Socket_94"]',text="Car Distance Min")
		GP(box,mod,'["Socket_95"]',text="Intersection Distance")
		GP(box,mod,'["Socket_96"]',text="Delete Cars Probability")
		GL(box,"Simulation Settings")
		GP(box,mod,'["Socket_98"]',text="Min Speed")
		GP(box,mod,'["Socket_99"]',text="Max Speed")
		GP(box,mod,'["Socket_100"]',text="Seed")
		GP(box,mod,'["Socket_101"]',text="car headlights")
		row=box.row()
		row.prop_search(mod,'["Socket_102"]',bpy.data,"collections",text=g("Car Model"),icon='OUTLINER_COLLECTION')
		row=box.row()
		row.prop_search(mod,'["Socket_103"]',bpy.data,"collections",text=g("Front Wheels"),icon='OUTLINER_COLLECTION')
		row=box.row()
		row.prop_search(mod,'["Socket_104"]',bpy.data,"collections",text=g("Back Wheels"),icon='OUTLINER_COLLECTION')
		row=box.row()
		row.prop_search(mod,'["Socket_105"]',bpy.data,"collections",text=g("Car Lights"),icon='OUTLINER_COLLECTION')
		GP(box,mod,'["Socket_106"]',text="Instance Seed")
		GP(box,mod,'["Socket_107"]',text="Min Scale")
		GP(box,mod,'["Socket_108"]',text="Max Scale")
		GP(box,mod,'["Socket_109"]',text="Scale Seed")
		material=bpy.data.materials.get("CityGen car material")
		if material is None:
			GL(layout,"Material 'CityGen car material' not found.",icon='ERROR')
			return
		if not material.use_nodes:
			GL(layout,"Material 'CityGen car material' does not use nodes.",icon='ERROR')
			return
		color_ramp_node=None
		for node in material.node_tree.nodes:
			if node.type=='VALTORGB':
				color_ramp_node=node
				break
		if color_ramp_node is None:
			GL(layout,"No 'Color Ramp' node found in material 'CityGen car material'.",icon='ERROR')
			return
		box=layout.box()
		GL(box,"Car Colors:")
		box.template_color_ramp(color_ramp_node,"color_ramp",expand=True)
def update_customheight(self,context):
	value=context.scene.height_value
	if context.object.mode=='EDIT' and context.object.type=='MESH':
		bpy.ops.object.mode_set(mode='OBJECT')
		mesh=context.object.data
		for poly in mesh.polygons:
			if poly.select:
				if "Custom_Height" not in mesh.attributes:
					mesh.attributes.new(name="Custom_Height",type='INT',domain='FACE')
				mesh.attributes["Custom_Height"].data[poly.index].value=value
		bpy.ops.object.mode_set(mode='EDIT')
def update_custom_facade_asset_index(self,context):
	value=context.scene.custom_facade_asset_index
	if context.object.mode=='EDIT' and context.object.type=='MESH':
		bpy.ops.object.mode_set(mode='OBJECT')
		mesh=context.object.data
		for poly in mesh.polygons:
			if poly.select:
				if "custom Facade Asset index" not in mesh.attributes:
					mesh.attributes.new(name="custom Facade Asset index",type='INT',domain='FACE')
				mesh.attributes["custom Facade Asset index"].data[poly.index].value=value
		bpy.ops.object.mode_set(mode='EDIT')
def update_custom_ground_asset_index(self,context):
	value=context.scene.custom_ground_asset
	if context.object.mode=='EDIT' and context.object.type=='MESH':
		bpy.ops.object.mode_set(mode='OBJECT')
		mesh=context.object.data
		for poly in mesh.polygons:
			if poly.select:
				if "custom Ground Floor Asset index" not in mesh.attributes:
					mesh.attributes.new(name="custom Ground Floor Asset index",type='INT',domain='FACE')
				mesh.attributes["custom Ground Floor Asset index"].data[poly.index].value=value
		bpy.ops.object.mode_set(mode='EDIT')
class MESH_OT_SetmodernBuildingAttribute(bpy.types.Operator):
	bl_idname="mesh.set_modern_building_attribute";bl_label=g("Set Modern Building")
	value: bpy.props.IntProperty()
	def execute(self,context):
		if context.object.mode=='EDIT' and context.object.type=='MESH':
			bpy.ops.object.mode_set(mode='OBJECT')
			mesh=context.object.data
			for poly in mesh.polygons:
				if poly.select:
					if "modern building" not in mesh.attributes:
						mesh.attributes.new(name="modern building",type='INT',domain='FACE')
					mesh.attributes["modern building"].data[poly.index].value=self.value
			bpy.ops.object.mode_set(mode='EDIT')
		return {'FINISHED'}
class MESH_OT_DeleteBuildingAttribute(bpy.types.Operator):
	bl_idname="mesh.delete_building_attribute";bl_label=g("Delete Building")
	value: bpy.props.IntProperty()
	def execute(self,context):
		if context.object.mode=='EDIT' and context.object.type=='MESH':
			bpy.ops.object.mode_set(mode='OBJECT')
			mesh=context.object.data
			for poly in mesh.polygons:
				if poly.select:
					if "Delete Building" not in mesh.attributes:
						mesh.attributes.new(name="Delete Building",type='INT',domain='FACE')
					mesh.attributes["Delete Building"].data[poly.index].value=self.value
			bpy.ops.object.mode_set(mode='EDIT')
		return {'FINISHED'}
def update_zshape_amount(self,context):
	value=context.scene.zshape
	if context.object.mode=='EDIT' and context.object.type=='MESH':
		bpy.ops.object.mode_set(mode='OBJECT')
		mesh=context.object.data
		for poly in mesh.polygons:
			if poly.select:
				if "Zshape Amount" not in mesh.attributes:
					mesh.attributes.new(name="Zshape Amount",type='INT',domain='FACE')
				mesh.attributes["Zshape Amount"].data[poly.index].value=value
		bpy.ops.object.mode_set(mode='EDIT')
def update_zshape_height(self,context):
	value=context.scene.zshape_height
	if context.object.mode=='EDIT' and context.object.type=='MESH':
		bpy.ops.object.mode_set(mode='OBJECT')
		mesh=context.object.data
		for poly in mesh.polygons:
			if poly.select:
				if "Zshape Height" not in mesh.attributes:
					mesh.attributes.new(name="Zshape Height",type='INT',domain='FACE')
				mesh.attributes["Zshape Height"].data[poly.index].value=value
		bpy.ops.object.mode_set(mode='EDIT')
def update_zshape_insert(self,context):
	value=context.scene.zshape_insert
	if context.object.mode=='EDIT' and context.object.type=='MESH':
		bpy.ops.object.mode_set(mode='OBJECT')
		mesh=context.object.data
		for poly in mesh.polygons:
			if poly.select:
				if "Zshape insert" not in mesh.attributes:
					mesh.attributes.new(name="Zshape insert",type='FLOAT',domain='FACE')
				mesh.attributes["Zshape insert"].data[poly.index].value=value
		bpy.ops.object.mode_set(mode='EDIT')
class CG_Building_Panel(bpy.types.Panel):
	bl_idname="CG_Building_Panel";bl_label="";bl_space_type='VIEW_3D';bl_region_type='UI';bl_category=TB;bl_parent_id='CG_Setting_panel';bl_options={'DEFAULT_CLOSED'}
	def draw_header(S,_):GL(S.layout,"Building Settings")
	def draw(self,context):
		layout=self.layout
		scene=context.scene
		obj=context.object
		if obj and obj.modifiers:
			mod=obj.modifiers.get("City_Generator_2.0")
			if mod:
				box=layout.box()
				GP(box,mod,'["Socket_112"]',text="Building Height Min")
				GP(box,mod,'["Socket_113"]',text="Building Height Max")
				GP(box,mod,'["Socket_114"]',text="Seed")
				GP(box,mod,'["Socket_120"]',text="Switch Asset Type")
				GP(box,mod,'["Socket_115"]',text="Asset Seed")
class CG_Building_Advanced_Panel(bpy.types.Panel):
	bl_idname="CG_Building_Advanced_Panel";bl_label="";bl_space_type='VIEW_3D';bl_region_type='UI';bl_category=TB;bl_parent_id='CG_Building_Panel';bl_options={'DEFAULT_CLOSED'}
	def draw_header(S,_):GL(S.layout,"Advanced Settings")
	def draw(self,context):
		layout=self.layout
		scene=context.scene
		obj=context.object
		if obj and obj.modifiers:
			mod=obj.modifiers.get("City_Generator_2.0")
			if mod:
				box=layout.box()
				row=box.row(align=True)
				row.scale_y=1.5
				row.label(icon='FACESEL')
				GP(row,scene,"height_value",text="Custom Height Value")
				row=box.row(align=True)
				row.scale_y=1.5
				row.label(icon='FACESEL')
				GP(row,scene,"custom_facade_asset_index",text="Custom Facade Asset")
				row=box.row(align=True)
				row.scale_y=1.5
				row.label(icon='FACESEL')
				GP(row,scene,"custom_ground_asset",text="Custom Ground Floor Asset")
				row=box.row()
				row.scale_y=1.5
				GO(row,"mesh.set_modern_building_attribute",text="Assign Modern Building",icon='FACESEL').value=1
				GO(row,"mesh.set_modern_building_attribute",text="Remove Modern Building",icon='FACESEL').value=0
				row=box.row()
				row.scale_y=1.5
				GO(row,"mesh.delete_building_attribute",text="Delete Building",icon='FACESEL').value=1
				GO(row,"mesh.delete_building_attribute",text="Add Building",icon='FACESEL').value=0
				row=box.row(align=True)
				row.scale_y=1.5
				row.label(icon='FACESEL')
				GP(row,scene,"zshape",text="ZShape Amount")
				row=box.row(align=True)
				row.scale_y=1.5
				row.label(icon='FACESEL')
				GP(row,scene,"zshape_height",text="ZShape Height")
				row=box.row(align=True)
				row.scale_y=1.5
				row.label(icon='FACESEL')
				GP(row,scene,"zshape_insert",text="ZShape Insert")
class CG_Building_Asset_distribution_Panel(bpy.types.Panel):
	bl_idname="CG_Building_Asset_Distribution_Panel";bl_label="";bl_space_type='VIEW_3D';bl_region_type='UI';bl_category=TB;bl_parent_id='CG_Building_Advanced_Panel';bl_options={'DEFAULT_CLOSED'}
	def draw_header(S,_):GL(S.layout,"Asset Distribution Settings")
	def draw(self,context):
		layout=self.layout
		obj=context.object
		if obj and obj.modifiers:
			mod=obj.modifiers.get("City_Generator_2.0")
			if mod:
				box=layout.box()
				GP(box,mod,'["Socket_116"]',text="Asset Layer Seed")
				GP(box,mod,'["Socket_117"]',text="Horizontal | Vertical Order")
				GP(box,mod,'["Socket_118"]',text="Seed")
				GP(box,mod,'["Socket_119"]',text="Mask Top Bottom Floors")
class CG_Building_Floor_Plan_Shape_Panel(bpy.types.Panel):
	bl_idname="CG_Building_Floor_Plan_Panel";bl_label="";bl_space_type='VIEW_3D';bl_region_type='UI';bl_category=TB;bl_parent_id='CG_Building_Advanced_Panel';bl_options={'DEFAULT_CLOSED'}
	def draw_header(S,_):GL(S.layout,"Floor Plan Shape Settings")
	def draw(self,context):
		layout=self.layout
		obj=context.object
		if obj and obj.modifiers:
			mod=obj.modifiers.get("City_Generator_2.0")
			if mod:
				box=layout.box()
				GP(box,mod,'["Socket_122"]',text="Randomise Shape")
				GP(box,mod,'["Socket_123"]',text="Probability")
				GP(box,mod,'["Socket_124"]',text="Seed")
				GP(box,mod,'["Socket_125"]',text="SubDiv Level")
				GP(box,mod,'["Socket_126"]',text="Offset Scale")
class CG_Building_Additional_Assets_Panel(bpy.types.Panel):
	bl_idname="CG_Building_Additional_Assets_Panel";bl_label="";bl_space_type='VIEW_3D';bl_region_type='UI';bl_category=TB;bl_parent_id='CG_Building_Advanced_Panel';bl_options={'DEFAULT_CLOSED'}
	def draw_header(S,_):GL(S.layout,"Additional Assets")
	def draw(self,context):
		layout=self.layout
		obj=context.object
		if obj and obj.modifiers:
			mod=obj.modifiers.get("City_Generator_2.0")
			if mod:
				box=layout.box()
				row=box.row()
				row.prop_search(mod,'["Socket_128"]',bpy.data,"collections",text=g("Fire Escapes Assets"),icon='OUTLINER_COLLECTION')
				row=box.row()
				GP(box,mod,'["Socket_129"]',text="Probability")
				GP(box,mod,'["Socket_130"]',text="Seed")
				row=box.row()
				row.prop_search(mod,'["Socket_131"]',bpy.data,"collections",text=g("Flag Signs"),icon='OUTLINER_COLLECTION')
				row=box.row()
				GP(box,mod,'["Socket_132"]',text="Probability")
				GP(box,mod,'["Socket_133"]',text="Seed")
				GP(box,mod,'["Socket_134"]',text="Floor Max")
				GP(box,mod,'["Socket_135"]',text="Seed")
				GP(box,mod,'["Socket_136"]',text="Scale Seed")
				GP(box,mod,'["Socket_137"]',text="Position Seed")
				row=box.row()
				row.prop_search(mod,'["Socket_138"]',bpy.data,"collections",text=g("Scaffolding Assets"),icon='OUTLINER_COLLECTION')
				row=box.row()
				GP(box,mod,'["Socket_139"]',text="Select Edges")
				GP(box,mod,'["Socket_140"]',text="Seed")
class CG_Building_Roof_Panel(bpy.types.Panel):
	bl_idname="CG_Building_Roof_Assets_Panel";bl_label="";bl_space_type='VIEW_3D';bl_region_type='UI';bl_category=TB;bl_parent_id='CG_Building_Advanced_Panel';bl_options={'DEFAULT_CLOSED'}
	def draw_header(S,_):GL(S.layout,"Roof Settings")
	def draw(self,context):
		layout=self.layout
		obj=context.object
		if obj and obj.modifiers:
			mod=obj.modifiers.get("City_Generator_2.0")
			if mod:
				box=layout.box()
				row=box.row()
				GL(row,"Roof Material: ",icon='MATERIAL')
				row.prop_search(mod,'["Socket_147"]',bpy.data,"materials",text=g(""))
				row=box.row()
				GL(row,"Roof Material: ",icon='MATERIAL')
				row.prop_search(mod,'["Socket_148"]',bpy.data,"materials",text=g(""))
				row=box.row()
				GL(row,"Roof Material: ",icon='MATERIAL')
				row.prop_search(mod,'["Socket_149"]',bpy.data,"materials",text=g(""))
				row=box.row()
				GP(box,mod,'["Socket_164"]',text="Seed")
				GP(box,mod,'["Socket_174"]',text="Distance Min")
				GP(box,mod,'["Socket_175"]',text="Density Factor")
				GP(box,mod,'["Socket_176"]',text="Distance From Edge")
				GP(box,mod,'["Socket_177"]',text="Scale Min")
				GP(box,mod,'["Socket_178"]',text="Scale Max")
				GP(box,mod,'["Socket_179"]',text="Seed")
				row=box.row()
				row.prop_search(mod,'["Socket_180"]',bpy.data,"collections",text=g("Asset Type 1"),icon='OUTLINER_COLLECTION')
				row=box.row()
				row.prop_search(mod,'["Socket_181"]',bpy.data,"collections",text=g("Asset Type 2"),icon='OUTLINER_COLLECTION')
def update_emission_settings(self,context):
	material_names=["CityGen_Red_Emission","CityGen_Green_Emission","CityGen_Blue_Emission","CityGenLamp_Emission","CityGen_Yellow_Emission"]
	emission_strength=context.scene.global_emission_strength
	for mat_name in material_names:
		mat=bpy.data.materials.get(mat_name)
		if mat is not None:
			node=mat.node_tree.nodes.get("Emission")  # Assuming the node is named "Emission"
			if node is not None:
				node.inputs[1].default_value=emission_strength
def add_emission_properties():
	bpy.types.Scene.global_emission_strength=bpy.props.FloatProperty(name="Global Emission Strength",description="调整全部城市生成自发光材质的自发光强度",default=1.0,min=0.0,max=100.0,update=update_emission_settings)
class CG_Night_Lighting_Panel(bpy.types.Panel):
	bl_idname="CG_Night_Lighting_Panel";bl_label="";bl_space_type='VIEW_3D';bl_region_type='UI';bl_category=TB;bl_parent_id='CG_Setting_panel';bl_options={'DEFAULT_CLOSED'}
	def draw_header(S,_):GL(S.layout,"Night_Lighting Settings")
	def draw(self,context):
		layout=self.layout
		obj=context.object
		node_group=bpy.data.node_groups.get("street light color")
		if node_group is None:
			GL(layout,"Node group 'street light color' not found.",icon='ERROR')
			return
		color_ramp_node=None
		for node in node_group.nodes:
			if node.type=='VALTORGB':
				color_ramp_node=node
				break
		if color_ramp_node is None:
			GL(layout,"No 'Color Ramp' node found in 'street light color'.",icon='ERROR')
			return
		box=layout.box()
		GL(box,"Street Light Color:")
		box.template_color_ramp(color_ramp_node,"color_ramp",expand=True)
		if obj and obj.modifiers:
			mod=obj.modifiers.get("City_Generator_2.0")
			if mod:
				GP(box,mod,'["Socket_64"]',text="Street Lights")
				GP(box,mod,'["Socket_65"]',text="Street Lights Cycles Optimisation")
				GP(box,mod,'["Socket_63"]',text="Spot Light")
				GP(box,mod,'["Socket_101"]',text="Car Headlights")
				row=box.row()
				GP(box,context.scene,"global_emission_strength",text="Emission Materials Strength")
def update_parallax_settings(scene,context=None):
	material_names=["CityGen_Interior_Room_Shader","CityGen_Interior_Office_Shader","CityGen_Interior_Store_Shader"]
	for mat_name in material_names:
		mat=bpy.data.materials.get(mat_name)
		if mat is not None:
			node=mat.node_tree.nodes.get("Group")
			if node is not None:
				node.inputs[0].default_value=scene.room_seed
				node.inputs[1].default_value=scene.close_roller_shutter
				node.inputs[2].default_value=scene.close_curtains
				node.inputs[3].default_value=scene.curtain_shutter_seed
				node.inputs[4].default_value=scene.randomise_hue
				node.inputs[5].default_value=scene.change_hue
				node.inputs[6].default_value=scene.emission_strength
				node.inputs[7].default_value=scene.light_probability
				node.inputs[8].default_value=scene.seed
def frame_change_handler(scene):
	update_parallax_settings(scene)
def property_update_callback(self,context):
	update_parallax_settings(context.scene)
def add_custom_properties():
	bpy.types.Scene.room_seed=bpy.props.FloatProperty(name="Room Seed",description="调整全部材质的房间种子",default=0.0,min=0.0,max=100.0,update=property_update_callback)
	bpy.types.Scene.close_roller_shutter=bpy.props.FloatProperty(name="Close Roller Shutter",description="调整全部材质的滚轮快门闭合",default=0.0,min=0.0,max=1.0,update=property_update_callback)
	bpy.types.Scene.close_curtains=bpy.props.FloatProperty(name="Close Curtains",description="调整全部材质的窗帘关闭",default=0.5,min=0.0,max=1.0,update=property_update_callback)
	bpy.types.Scene.curtain_shutter_seed=bpy.props.FloatProperty(name="Curtain | Shutter Seed",description="调整全部材质的窗帘或快门种子",default=0.0,min=0.0,max=100.0,update=property_update_callback)
	bpy.types.Scene.randomise_hue=bpy.props.FloatProperty(name="Randomise Hue",description="随机化全部材质的色相",default=0.0,min=0.0,max=1.0,update=property_update_callback)
	bpy.types.Scene.change_hue=bpy.props.FloatProperty(name="Change Hue",description="调整全部材质的色相变化",default=0.5,min=-1.0,max=1.0,update=property_update_callback)
	bpy.types.Scene.emission_strength=bpy.props.FloatProperty(name="Emission Strength",description="调整全部材质的自发光强度",default=0.0,min=0.0,max=100.0,update=property_update_callback)
	bpy.types.Scene.light_probability=bpy.props.FloatProperty(name="Light Probability",description="调整全部材质的灯光概率",default=0.5,min=0.0,max=1.0,update=property_update_callback)
	bpy.types.Scene.seed=bpy.props.FloatProperty(name="Seed",description="调整全部材质的种子",default=0.0,min=0.0,max=100.0,update=property_update_callback)
def register_handlers():
	bpy.app.handlers.frame_change_pre.append(frame_change_handler)
class InteriorPanel(bpy.types.Panel):
	bl_idname="SCENE_PT_parallax_settings";bl_label="";bl_space_type='VIEW_3D';bl_region_type='UI';bl_category=TB;bl_parent_id='CG_Night_Lighting_Panel';bl_options={'DEFAULT_CLOSED'}
	def draw_header(S,_):GL(S.layout,"Interior Settings")
	def draw(self,context):
		layout=self.layout
		GP(layout,context.scene,"emission_strength",text="Emission Strength")
		GP(layout,context.scene,"light_probability",text="Light Probability")
		GP(layout,context.scene,"seed",text="Seed")
		GP(layout,context.scene,"randomise_hue",text="Randomise Hue")
		GP(layout,context.scene,"change_hue",text="Change Hue")
		GP(layout,context.scene,"room_seed",text="Room Seed")
		GP(layout,context.scene,"close_roller_shutter",text="Close Roller Shutter")
		GP(layout,context.scene,"close_curtains",text="Close Curtains")
		GP(layout,context.scene,"curtain_shutter_seed",text="Curtain | Shutter Seed")
class THE_CITY_GENERATOR_PR(bpy.types.AddonPreferences):
	V:bpy.props.BoolProperty(default=1,name='Confirm version compatibility')
	Y:bpy.props.EnumProperty(name="Language",items=[("A","","英文",I("A"),0),("B","","中文",I("B"),1),("C","","中英对照",I("C"),2),("D","","英中对照",I("D"),3)],default=YYY,update=UPL)
	C:bpy.props.StringProperty(name="Category",description="选择面板类别的名称",default=TB,update=UPG)
	bl_idname=__package__.split('.')[0]
	def draw(self,context):layout=self.layout.column_flow(columns=2,align=1);DH(self,context,layout);layout.template_icon(icon_value=I("1"),scale=12);GP(layout,self,"C");X(self,context,layout);layout=self.layout
class MESH_CHECK_GPU_EDTION_PT_M(bpy.types.Panel):
	bl_idname="MESH_CHECK_GPU_EDTION_PT_M";bl_label=BT;bl_category=TB;bl_space_type='VIEW_3D';bl_region_type='UI';bl_options={"DEFAULT_CLOSED"}
	def draw_header_preset(S,_):R=S.layout.row();R.operator("preferences.addon_show",icon_value=I("S"),emboss=1,depress=1,text="").module=__package__.split('.')[0]
	def draw_header(S,_):S.layout.operator("wm.url_open",icon_value=I("0"),text="").url=BL+SP
	def draw(S,_):L=S.layout;DH(S,_,L)
CL=[MESH_CHECK_GPU_EDTION_PT_M,CG_OT_Import_Node_Group,CG_OT_Apply_Node_Group,CG_PT_Main_Panel,CG_Setting_Panel,CG_General_Setting_Panel,CG_Street_Setting_Panel,CG_Park_Setting_Panel,CG_Street_Adv_Setting_Panel,CG_OT_Duplicate_Object,CG_Traffic_Sim_Panel,CG_Night_Lighting_Panel,CG_Building_Panel,CG_Building_Advanced_Panel,CG_Building_Asset_distribution_Panel,CG_Building_Floor_Plan_Shape_Panel,CG_Building_Additional_Assets_Panel,CG_Building_Roof_Panel,MESH_OT_SetLowPolyAttribute,MESH_OT_SetmodernBuildingAttribute,MESH_OT_DeleteBuildingAttribute,MESH_OT_AddParkAttribute,MESH_OT_Add_Intersection_Grid,MESH_OT_Delete_CrossWalk,MESH_OT_Add_Bus_Lane,MESH_OT_delete_Trees_Edge,InteriorPanel]
def register():
	RCL(CL)
	bpy.types.Scene.height_value=bpy.props.IntProperty(name="Height Value",default=0,min=0,max=1000,update=update_customheight)
	bpy.types.Scene.custom_facade_asset_index=bpy.props.IntProperty(name="Custom Facade Asset Index",default=0,min=0,max=500,update=update_custom_facade_asset_index)
	bpy.types.Scene.custom_ground_asset=bpy.props.IntProperty(name="Custom Ground Floor Asset Index",default=0,min=0,max=500,update=update_custom_ground_asset_index)
	bpy.types.Scene.assign_low_poly=bpy.props.IntProperty(name="Assign Low Poly",default=0,min=0,max=500,update=update_custom_ground_asset_index)
	bpy.types.Scene.zshape=bpy.props.IntProperty(name="Zshape Amount",default=0,min=0,max=500,update=update_zshape_amount)
	bpy.types.Scene.zshape_height=bpy.props.IntProperty(name="Zshape Height",default=0,min=0,max=500,update=update_zshape_height)
	bpy.types.Scene.zshape_insert=bpy.props.FloatProperty(name="Zshape Insert",default=0,min=-0.75,max=500,subtype='DISTANCE',update=update_zshape_insert)
	add_custom_properties()
	register_handlers()
def unregister():
	UCL(CL)
	if frame_change_handler in bpy.app.handlers.frame_change_pre:bpy.app.handlers.frame_change_pre.remove(frame_change_handler)
	for i in ["height_value","custom_facade_asset_index","custom_ground_asset","assign_low_poly","zshape","zshape_height","zshape_insert","room_seed","close_roller_shutter","close_curtains","curtain_shutter_seed","randomise_hue","change_hue","emission_strength","light_probability","seed"]:
		try:delattr(bpy.types.Scene,i)
		except:pass
if __name__=="__main__":register()
