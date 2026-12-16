Rmin,Rmax,SP,TB,ZW,EW=(4,2,0),(5,0,0),'BV1Z1pfzKE3z','🏠️','城市创建','The City Generator'
BD={'Acs - Railing Generator':'BV19b421b78h','Archi Mesh':'BV1eQ6DYrEy8','ArchiPack':'BV1e2421F7bF','autobuilding':'BV1HMjUzFEVY','BuildingTools':'BV1ypJVzCEDv','FenceMakerV1p5':'BV1Jb421i76U','Flooring':'BV1YW42197qV','GN_Architectural_Pack':'BV1WWr8YPEGA','House Craft':'BV1zxzwY3EGs','Icity':'BV1N4UpYeEg4','Night and Day City Buildings':'BV1rS411w7jC','Parisian_building':'BV1sEcQe1EP6','Procedural Alleys':'BV1nKsdeCEoz',}

import bpy,json,blf,unicodedata,re,os,bmesh,sys,time,webbrowser,bpy.utils.previews;from bpy.props import (BoolProperty,CollectionProperty,EnumProperty,FloatProperty,FloatVectorProperty,IntProperty,PointerProperty,StringProperty);from bpy.types import (AddonPreferences,Modifier,Operator,Panel,PropertyGroup,WindowManager);from pathlib import Path;from os.path import dirname as DP,join as JP,basename as BP,realpath as RP,exists as EP
AK,FP,IT,CL,VE,BL,PC={},DP(DP(RP(__file__))),[],[],bpy.app.version,"https://www.bilibili.com/video/",{};BT=ZW+" ("+EW+")"
def _lang_path():
	try:
		return Path(JP(bpy.utils.user_resource('CONFIG',path='city_forge',create=True),'Y'))
	except Exception:
		return Path(JP(DP(FP),"Y"))
YP=_lang_path()
def ID_TYPE(V):return V.rna_type.identifier if hasattr(V,'rna_type') else V.type if hasattr(V,'type') else 'UNKNOWN'
if bpy.app.version < Rmin:raise RuntimeError(f"最低需要 Blender {'.'.join(map(str,Rmin))}")
def EV(L,K,T=""):
	if K.startswith("_"):L.label(text=T,icon_value=I(K))
	else:L.label(text=T,icon=f"EVENT_{K.upper()}")
global IC;IC=bpy.utils.previews.new()
def IF(s):return "TRIA_DOWN" if s else "TRIA_RIGHT"
def DR(S,_,L):G=L.grid_flow(row_major=1,align=1,columns=5);G.label(text="",icon_value=I("CH"));GE(G,P(),"X")
def DH(S,_,L):
	G=L.grid_flow(row_major=1,align=1,columns=7);G.prop (P(),"Y",text=g("Language"),expand=1);G.operator ("wm.url_open",text="",icon_value=I("E")).url=BL+SP;G.operator ("wm.url_open",text="",icon_value=I("F")).url="https://space.bilibili.com/454791153/video";G.operator ("wm.url_open",text="",icon_value=I("G")).url="https://www.youtube.com/@GjjBlender"
	if P().V and VE>Rmax:L.alert=1;GL(L,f"{BT}\nWhen publishing Blender The highest support is {Rmax[0]}.{Rmax[1]}.{Rmax[2]},current version{bpy.app.version_string}Belonging to subsequent versions，Please test the usability yourself，If you have any questions, please click on the blue button above 📺 icon，Take screenshots of relevant videos on Bilibili and leave a message，I will try my best to update and upgrade as much as possible！Charging users are given priority consideration🤔");GP(L,P(),"V",icon="INFO")
if not YP.exists():
	try:
		YP.parent.mkdir(parents=True,exist_ok=True)
		with open(YP,'w') as f:f.write("B")
	except Exception:pass
try:
	with open(YP,"r") as f:YYY=f.read()
except Exception:YYY="B"
def _YL():
	try:return open(YP).read().strip() or "B"
	except Exception:return "B"
def P():
	A=bpy.context.preferences.addons.get(__package__.split('.')[0])
	return A.preferences if A else None
from functools import lru_cache;from pathlib import Path;_ZD={};_PATT=None;_TSVT=0
def _UPC(fp):
	global _ZD,_PATT,_TSVT;P=Path(fp)/"G"/"list.tsv";T=os.path.getmtime(P)
	if T !=_TSVT:
		with open(P) as f:_ZD={k:v for k,v in (x.strip().split('\t') for x in f)}
		_PATT=re.compile('|'.join(map(re.escape,_ZD.keys())));_TSVT=T
def g(E,T=''):
	M=_YL() if not T else T
	if not E or len(E) < 2 or ' ›' in E or M=='A':return E
	_UPC(FP);El=E.lower();Z=_PATT.sub(lambda m: _ZD[m.group()],El);Z=re.sub(r'(?<=[〇-龟])\s+(?=[〇-龟])','',Z)
	return Z if M=='B' else f"{Z} ›{E}" if M=='C' else f"{E} ›{Z}"
def X(S,_,L):
	b=[os.listdir(p) for p in bpy.utils.script_paths(subdir="addons",check_all=1)];import addon_utils;GL(L,"Relevant Addon",icon_value=I("DD"));G=L.row();T=0
	for k,v in BD.items():
		c=any(k.replace(' ','') in i or k in i for i in b);T+=1;A=0 if not c else (addon_utils.check(k)[1] !=0)
		if not c:G.alert=1;GO(G,"wm.url_open",icon="NLA_PUSHDOWN",text=k).url=BL + v
		elif A==0:G.alert=0;GO(G,"preferences.addon_enable",icon="CHECKBOX_DEHLT",text=k).module=k
		else:G.alert=0;R=G.row(align=1);GO(R,"preferences.addon_disable",icon="CHECKBOX_HLT",text="").module=k ;GO(R,"preferences.addon_show",icon='SETTINGS',text=k).module=k
		if T %2==0:G=L.row()
def I(N):
	global IC;P=N if os.path.isfile(N) else JP(FP,"G",str(N)+".png")
	if not EP(P) or (IC.get(P) is None and not IC.load(P,P,"IMAGE")):return 1
	return IC[P].icon_id

IT=dict()
def ITM(I,N,D,P,U):
	A=str(I)+"\0"+str(N)+"\0"+str(D)+"\0"+str(P)+"\0"+str(U)
	if not A in IT:IT[A]=(I,N,D,P,U)
	return IT[A]
def FK(L,K,N):
	km,kmi=AK[K];M=bpy.context.window_manager.keyconfigs.user.keymaps[km.name].keymap_items
	for k in M:
		T=0
		if kmi.idname==k.idname:
			T=1
			for n in dir(kmi.properties):
				if not n in ["bl_rna","rna_type"] and not n[0]=="_":
					if n in kmi.properties and n in k.properties and not kmi.properties[n]==k.properties[n]:T=0
		if T:R=L.row();R.label(text=g(N),icon_value=I("K"));R.prop(k,'type',text="",full_event=1)
def PE(P):
	import inspect as i;f=i.currentframe().f_back
	try:eval(P,f.f_globals,f.f_locals);return 1
	except:return 0
	finally:del f
def UPL(s,_):
	try:
		YP.parent.mkdir(parents=True,exist_ok=True)
		with open(YP,"w") as f:f.write(P().Y)
	except Exception as e:
		print("[CityGen] 语言设置保存失败:",e)
def IZ(N):return any('〇' <=i <='龟' for i in N)
def GC(L):
	W=bpy.context.region.width-40;IT='A'
	if VE < (4,0,0):blf.size(0,12,bpy.context.preferences.system.dpi)
	else:blf.size(0,12)
	while blf.dimensions(0,IT)[0] <=W:IT +='A'
	return int(len(IT)-6)
def CT(s):return sum(2 if unicodedata.east_asian_width(c) in ['F','W'] else 1 for c in s)
def WT(T,W,I=0):
	l=[];c="";v=W-4 if I else W
	for x in list(T):
		t=(c + x) if c else x;n=CT(t)
		if n <=v:c=t
		else:p="-" * ("a" <=x[0] <="z");l.append(c + p);c=x;v=W
	if c:l.append(c)
	return l
def GL(L,T,**K):
	R=L.row();Z=g(T,"B");W=GC(L)
	x=_YL()
	if 'icon' in K:R.label(**K,text="")
	elif 'icon_value' in K:R.template_icon(icon_value=K["icon_value"])
	I=1 if ('icon' in K or 'icon_value' in K) else 0
	if CT(g(T))< W:return R.label(text=g(T))
	O=WT(T,W,I) if x=="A" else WT(Z,W,I) if x=="B" else WT(Z,W,I) + WT("　　"+T,W) if x=="C" else WT(T,W,I)+WT("　　"+Z,W) if x=="D" else []
	for i in O:R.label(text=i);R=L.row()
def GO(L,O,**K):
	text=K.pop('text',None)
	if text==None:
		op_class=next((cls for cls in bpy.types.Operator.__subclasses__() if getattr(cls,'bl_idname','').lower()==O.lower()),None)
		text=op_class.bl_label if op_class else O.replace('_',' ').title()
	return L.operator(O,text=g(text),**K)
def GM(L,O,**K):
	text=K.pop('text',None)
	if text is None:
		if isinstance(O,str):
			menu_class=next((cls for cls in bpy.types.Menu.__subclasses__() if getattr(cls,'bl_idname','')==O),None)
			text=menu_class.bl_label if menu_class else O.replace('_',' ').title()
		elif hasattr(O,'bl_label'):text=O.bl_label
	if text is not None:K['text']=g(text) if text else text
	return L.menu(O,**K)
def GE(L, D, E, N=None, **K):
	P=D.rna_type.properties.get(E) if hasattr(D,'rna_type') else D.bl_rna.properties.get(E) if hasattr(D,'bl_rna') else None;T=K.pop('text',None)
	if P and getattr(P,'enum_items',None):
		if T:GL(L,T+":")
		G = L.grid_flow(row_major=True, align=True, columns=N if N is not None else len(P.enum_items))
		for i in P.enum_items:G.prop_enum(D, E,i.identifier, text=g(i.name))
	else:
		GP(L, D, E, **K)
def GU(L,D,E,N,**K):
	T=K.pop('text',None)
	if T is None:T=getattr(E,'name',N)
	return L.prop_enum(D,E,N,text=g(T),**K)
def GP(L,D,E,**K):
	prop_info=None
	if "full_event" in K:return L.prop(D,E,text=g(text),**K)
	try:prop_info=D.bl_rna.properties.get(E,None)
	except AttributeError:pass
	text=K.pop('text',None)
	if not text:
		if prop_info:text=prop_info.name
		else:text=E.replace('_',' ').title()
	#if prop_info and hasattr(prop_info,'enum_items'):return GE(L,D,E,text=text,**K)
	return L.prop(D,E,text=g(text),**K)
def SGP(L,S,P):return [GP(L,S,i) for i in P]
def GR(S,*K):
	t='INFO';m=None
	if len(K)==1:m=K[0]
	elif len(K)==2:
		if isinstance(K[0],(set,dict,list)):t=next(iter(K[0]))if K[0]else'INFO';m=K[1]
		elif K[0].upper()in{'INFO','WARNING','ERROR','DEBUG'}:t=K[0].upper();m=K[1]
		else:m=K[0];t=K[1].upper()
	if m is None:return
	S.report({t},str(m)if any('\u4e00'<=c<='\u9fff'for c in str(m))else g(m))
def MK(m):
	try:__import__(m)
	except:
		import sys,subprocess as s,importlib as l
		try:s.check_call([sys.executable,"-m","pip","install",m])
		except:return 0
	finally:globals()[m]=l.import_module(m)
	return 1
def EB(N):
	if N in bpy.context.preferences.addons:return
	try:bpy.ops.preferences.addon_enable(module=N)
	except Exception:raise RuntimeError(f"插件 {N} 启用失败，请从首选项手动安装。")
def KX(n):
	bpy.ops.object.select_all(action='DESELECT');OB = [i for i in bpy.context.visible_objects if i.name.startswith(n)]
	if not OB:print(f"警告：未找到名为'{n}'的可见对象");return
	o = OB[0];o.select_set(True);bpy.context.view_layer.objects.active = o;bpy.ops.view3d.view_selected(use_all_regions=False)
def EIT(L,D,E,T,N=1):
	G=L.grid_flow(row_major=1,align=1,columns=N)
	for i in T:G.prop_enum(D,E,i,text=g(i.capitalize().replace("_"," ")))
def CKD(n):import addon_utils;return addon_utils.check(n)[1]+addon_utils.check('bl_ext.blender_org.'+n)[1]+addon_utils.check('bl_ext.user_default.'+n)[1]
def CKB(L,K):
	N=K if VE<(4,2,0) else "bl_ext.blender_org."+K
	if(bpy.context.preferences.addons.get(N) is None):GO(L,"preferences.addon_enable",text="Install "+K,icon='URL').module=N
def CKA(L,K,V):
	b=[os.listdir(p) for p in bpy.utils.script_paths(subdir="addons",check_all=1)];c=1
	import addon_utils;
	for i in b:
		if K.replace(' ','') in i or K in i:c=0;break
	if c:L.operator ("wm.url_open",icon="NLA_PUSHDOWN",text=g('Download：'+K)).url=BL+V;return
	elif addon_utils.check(K)[1]==0:L.operator ("preferences.addon_enable",icon_value=I(K),text=g('Enable：'+K)).module=K;return
	else:pass
def TEO():return len([x for x in bpy.context.selected_objects if x.type in('MESH','CURVE')])>1
def DBG(N):print (f"【{N}】"+N)
def RCL(l):
	for i in l:
		try:bpy.utils.register_class(i)
		except Exception as e:print(e)
def UCL(l):
	for i in reversed(l):
		try:bpy.utils.unregister_class(i)
		except Exception as e:print(e)
def UPS(S,_):
	if not _ or not hasattr(_,'space_data'): return
	if P().X=="SOLID":
		_.space_data.shading.type='SOLID';_.space_data.shading.color_type='TEXTURE'
	elif P().X=="MATERIAL":
		_.space_data.shading.type='MATERIAL'
	elif P().X=="EEVEE":
		_.space_data.shading.type='RENDERED'
		try:_.scene.render.engine='BLENDER_EEVEE'
		except:_.scene.render.engine='BLENDER_EEVEE_NEXT'
	elif P().X=="Cycles":
		EB("cycles");_.space_data.shading.type='RENDERED';_.scene.render.engine='CYCLES';_.scene.cycles.preview_samples=128;_.scene.cycles.transparent_max_bounces=200
		if hasattr(_.scene.cycles,'device'):
			try:_.scene.cycles.device='GPU'
			except:pass

def GSP(S,L,O,n="",t=""):
	if bpy.app.version>=(4,2,3):h,p=L.panel_prop(S,n);GL(h,t);return p
	else:GP(L,S,n,text=t,emboss=0,toggle=1,icon="TRIA_DOWN" if O else "TRIA_RIGHT");return O
#panel=GSP(S,C,S.solver_open_state,"solver_open_state","Solver")
def UPG(s,_):
	if len(P().C.strip()):
		p=[c for c in bpy.types.Panel.__subclasses__() if hasattr(c,"bl_category") and c.__module__.startswith(__package__)]
		d={c.bl_idname:getattr(c,"bl_parent_id","") for c in p};q=[c for c in p if not d[c.bl_idname]];o=[]
		while q:
			c=q.pop(0);o.append(c)
			for k,v in d.items():
				if v==c.bl_idname:q.append(next(x for x in p if x.bl_idname==k))
		for c in reversed(o):
			try:bpy.utils.unregister_class(c)
			except:pass
		r=set()
		for c in o:
			c.bl_category=P().C;pid=getattr(c,"bl_parent_id","")
			if pid and pid not in r:continue
			try:bpy.utils.register_class(c);r.add(c.bl_idname)
			except:pass
