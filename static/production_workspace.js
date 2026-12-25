/* Standalone project production studio; storyboard data is read-only except explicit timeline reorder. */
(() => {
  'use strict';
  const G=window.ProductionGeometry;
  const E=x=>escapeHtml(x);
  const id=()=>`p_${(globalThis.crypto?.randomUUID?.()||`${Date.now()}_${Math.random().toString(36).slice(2)}`).replaceAll('-','')}`;
  const fmt=n=>Number(Number(n).toFixed(2)).toString();
  const kinds={character:'人物',scene:'场景',prop:'道具',costume:'服装',voice:'声音',other:'其他'};
  const statuses={planned:'待生成',generating:'生成中',review:'待验收',accepted:'已验收',redo:'需返工'};
  const results={accepted:'采用',rejected:'废片',pending:'待评估'};
  const threadStatuses={open:'已埋未收',planned:'回收已规划',resolved:'已回收'};
  const colors=['#5dd4e9','#ffc66c','#d39cff','#86e5a3','#ff8b9f','#a4bbff'];
  let dialog, panel, msg, doc, revision=0, projectId='', shotId='', tab='stage', selected='camera', timer=null, saving=null, dirty=false, conflict=false, drag=null, order=null, reorderBusy=false;
  const lookup=()=>state.activeProject?.id===projectId?state.activeProject:null;
  const flat=()=>{const out=[];for(const ep of lookup()?.episodes||[])for(const seg of ep.segments||[])for(const shot of seg.shots||[])out.push({ep,seg,shot,label:`${ep.ep_number} / ${seg.seg_code} / 镜${shot.shot_code}`});return out;};
  const current=()=>flat().find(x=>x.shot.id===shotId);
  const previous=()=>{const rows=flat(),i=rows.findIndex(x=>x.shot.id===shotId);return i>0?rows[i-1]:null;};
  const prevRecord=()=>doc.shots[previous()?.shot.id];
  const record=(create=false)=>{if(!shotId)return G.newShot();if(create&&!doc.shots[shotId])doc.shots[shotId]=G.newShot();return doc.shots[shotId]||G.newShot();};
  const asset=aid=>doc.assets.find(a=>a.id===aid);
  const objectName=o=>o.name||asset(o.assetId)?.name||'未命名';
  const safeImage=s=>typeof s==='string'&&/^data:image\/(png|jpeg|webp);base64,[A-Za-z0-9+/=]+$/.test(s)?s:'';
  const opt=(value,label,isSelected)=>`<option value="${E(value)}"${isSelected?' selected':''}>${E(label)}</option>`;
  const options=(values,currentValue)=>Object.entries(values).map(([v,l])=>opt(v,l,v===currentValue)).join('');
  const assetsOf=(kind,val,blank='未选择')=>opt('',blank,!val)+doc.assets.filter(a=>!kind||a.kind===kind).map(a=>opt(a.id,`${kinds[a.kind]} · ${a.name||'未命名'}`,a.id===val)).join('');
  const input=(label,path,value,type='text',extra='')=>`<label class="ps-field">${E(label)}<input type="${type}" data-path="${E(path)}" value="${E(value??'')}" ${extra}></label>`;
  const textarea=(label,path,value,placeholder='')=>`<label class="ps-field">${E(label)}<textarea rows="3" data-path="${E(path)}" placeholder="${E(placeholder)}">${E(value||'')}</textarea></label>`;
  const btn=(action,label,extra='')=>`<button class="ps-btn ${extra}" type="button" data-act="${action}">${E(label)}</button>`;
  const fileInput=(type,label,aid='')=>`<label class="ps-btn ps-file">${E(label)}<input type="file" accept="image/png,image/jpeg,image/webp" data-upload="${type}" data-id="${E(aid)}" aria-label="${E(label)}"></label>`;
  function setMessage(text,level='muted'){msg.textContent=text;msg.dataset.level=level;}
  function changed() {
    dirty=true;setMessage('有未保存修改','warn');clearTimeout(timer);
    if(!conflict)timer=setTimeout(()=>save(),650);
  }
  async function save() {
    clearTimeout(timer);
    if(!doc || !dirty)return true;
    if(conflict){setMessage('另一窗口已修改，先导出本地草稿再关闭重开。','warn');return false;}
    if(saving){await saving;return dirty&&!conflict?save():!dirty;}
    const pid=projectId,snapshot=G.copy(doc),rev=revision;
    dirty=false;setMessage('正在本机保存…');
    saving=(async()=>{
      try {
        const data=await api(`/api/projects/${encodeURIComponent(pid)}/production`,{method:'POST',body:JSON.stringify({revision:rev,workspace:snapshot})});
        revision=data.revision;setMessage(dirty?'有未保存修改':`已保存 · 本地版本 ${revision}`,'ok');return true;
      }catch(err){dirty=true;conflict=err.status===409;setMessage(`保存失败：${err.message}`,'warn');return false;}
      finally{saving=null;}
    })();
    return await saving;
  }
  async function flush(){clearTimeout(timer);if(saving)await saving;return !dirty || await save();}
  function exportBackup(){const b=new Blob([JSON.stringify({projectId,revision,workspace:doc},null,2)],{type:'application/json'});download(b,`${lookup()?.name||'project'}-production-backup.json`);}
  function download(blob,name){const u=URL.createObjectURL(blob),a=document.createElement('a');a.href=u;a.download=name.replace(/[\\/:*?"<>|]/g,'_');a.click();setTimeout(()=>URL.revokeObjectURL(u),1000);}
  async function copyText(text){try{await navigator.clipboard.writeText(text);setMessage('已复制提示词','ok');}catch{setMessage('自动复制不可用，请手动选择并复制提示词。','warn');}}
  async function open(){
    if(dialog?.open)return;
    if(!state.activeProject){showAlert('提示','请先选择项目');return;}
    await flushAllPendingShotSaves();
    if(state.pendingSaves.size||state.pendingPerfSaves.size||state.shotSavesInFlight){showAlert('提示','请先等待原分镜保存完成');return;}
    projectId=state.activeProject.id;shotId=getCurrentShot()?.id||flat()[0]?.shot.id||'';selected='camera';order=null;dirty=false;conflict=false;tab='stage3d';
    if(!dialog)buildDialog();
    setMessage('正在读取制作资料…');panel.innerHTML='<p class="ps-muted">正在加载…</p>';dialog.showModal();
    try{const data=await api(`/api/projects/${encodeURIComponent(projectId)}/production`);doc=data.workspace;revision=data.revision;renderShell();setMessage(`已连接本地资料 · 版本 ${revision}`,'ok');}
    catch(err){doc=null;setMessage(`加载失败：${err.message}`,'warn');panel.textContent='未能载入制作资料，请关闭窗口后重试。';}
  }
  async function close(){if(reorderBusy)return; if(doc&&!await flush()){if(!confirm('制作资料尚未保存。确定关闭并丢弃未保存改动？建议先导出草稿。'))return;}if(order&&!confirm('时间轴有未应用的调序，确定放弃？'))return;clearTimeout(timer);window.Studio3D?.unmount();dialog.close();doc=null;order=null;}
  function buildDialog(){
    dialog=document.createElement('dialog');dialog.id='productionDialog';dialog.className='ps-dialog';dialog.setAttribute('aria-labelledby','psTitle');
    dialog.innerHTML=`<header class="ps-header"><div><h2 id="psTitle">导演制作台 <small>v0.9</small></h2><div id="psProject" class="ps-muted"></div></div><div class="ps-h-actions"><span id="psMessage" role="status" class="ps-save"></span>${btn('backup','导出制作资料')}${btn('save','保存','ps-primary')}${btn('close','关闭 ✕')}</div></header>
      <nav class="ps-tabs" aria-label="制作台功能"><button data-tab="stage3d">三维摄影棚</button><button data-tab="stage">二维机位调度</button><button data-tab="assets">素材库与连续性</button><button data-tab="timeline">时间轴与提示词</button><button data-tab="review">跨集检查与伏笔</button><button data-tab="cost">制作验收与成本</button></nav>
      <div class="ps-context"><label>当前镜头 <select id="psShotSelect" aria-label="当前镜头"></select></label>${btn('prev','上一镜')}${btn('next','下一镜')}${btn('locate','定位到原分镜')}<span id="psShotInfo" class="ps-muted"></span></div><main id="psPanel" class="ps-panel"></main>`;
    document.body.appendChild(dialog);panel=dialog.querySelector('#psPanel');msg=dialog.querySelector('#psMessage');
    dialog.addEventListener('cancel',e=>{e.preventDefault();close();});
    dialog.addEventListener('click',handleClick);dialog.addEventListener('change',handleChange);dialog.addEventListener('input',handleInput);
    window.addEventListener('beforeunload',e=>{if(dialog.open&&(dirty||saving||order)){e.preventDefault();e.returnValue='';}});
  }
  function renderShell(){
    dialog.querySelector('#psProject').textContent=lookup()?.name||'未找到项目';
    const rows=flat();if(!rows.some(x=>x.shot.id===shotId))shotId=rows[0]?.shot.id||'';
    dialog.querySelector('#psShotSelect').innerHTML=rows.length?rows.map(x=>opt(x.shot.id,`${x.label} · ${(x.shot.subject_action||'').slice(0,45)}`,x.shot.id===shotId)).join(''):opt('','没有镜头',true);
    dialog.querySelector('#psShotInfo').textContent=current()?.shot.locked?'原分镜已锁定 · 制作笔记独立保存':'';
    dialog.querySelectorAll('[data-tab]').forEach(b=>{b.classList.toggle('active',b.dataset.tab===tab);b.setAttribute('aria-current',b.dataset.tab===tab?'page':'false');});
    renderPanel();
  }
  function pickShot(sid){if(sid===shotId)return;if(order&&current()?.seg.id!==flat().find(x=>x.shot.id===sid)?.seg.id){if(!confirm('当前段有未应用的调序，切换后放弃？')){dialog.querySelector('#psShotSelect').value=shotId;return;}order=null;}shotId=sid;selected='camera';renderShell();}
  function renderPanel(){window.Studio3D?.unmount();if(!doc)return;if(tab==='stage3d')renderStudio3D();else if(tab==='stage')renderStage();else if(tab==='assets')renderAssets();else if(tab==='timeline')renderTimeline();else if(tab==='review')renderReview();else renderCost();}
  function renderStudio3D(){
    if(!ensureShot())return noShot();
    if(!window.Studio3D){panel.innerHTML='<p class="ps-callout">三维引擎正在加载或浏览器不支持模块。请稍后重新打开此标签，或切换二维机位调度。</p>';return;}
    window.Studio3D.mount(panel,{
      record, changed, assets:()=>doc.assets, name:objectName, selection:()=>selected,
      duration:()=>Math.max(.1,G.plannedDuration(current()?.shot||{},record())||15),
      message:setMessage, download, demo:demoStage, copy:copyStage,
      adopt:()=>{if(record().sample&&confirm('确认将此示例采用为当前镜头的真实规划？')){record(true).sample=false;changed();renderPanel();}},
      add:addObject,
      remove:oid=>{const r=record(true);r.objects=r.objects.filter(o=>o.id!==oid);r.axis=r.axis.filter(x=>x!==oid);for(const k of r.motion||[])delete k.objects[oid];changed();},
      importModel:(filename,data,size)=>{
        if(doc.assets.length>=500||record().objects.length>=100)return setMessage('素材或场景物件数量已达上限','warn');
        const name=filename.replace(/\.glb$/i,'').slice(0,100),aid=id();
        const candidate={id:aid,kind:'prop',name,description:'本地自包含 GLB 模型；由使用者核对授权',reference:filename.slice(0,200),image:'',model:data,...(size?{modelSize:{width:size.width,height:size.height,depth:size.depth}}:{})};
        const projected=new TextEncoder().encode(JSON.stringify(doc)).length+data.length+1000;
        if(projected>15*1024*1024)return setMessage('制作资料接近16 MiB上限；请先清理或备份','warn');
        doc.assets.push(candidate);addObject('prop',aid,name);
      },
      applyPlan:result=>{
        const plan=result.plan,r=record(),models=result.models||[],refs=result.modelRefs||[];
        if(r.objects.length+plan.components.length>100||doc.assets.length+models.length+1>500){setMessage('新增组件超过每镜 100 个或项目 500 个素材上限','warn');return false;}
        if(r.objects.length&&!confirm('将新增片场组件加入当前镜头；保留现有人物、道具和摄影机。可能重叠，需要手工调整。继续？'))return false;
        const candidate=G.copy(doc),next=candidate.shots[shotId]||G.newShot(),sceneId=id();
        candidate.assets.push({id:sceneId,kind:'scene',name:plan.name,description:'独立可编辑的几何片场',reference:'',image:''});
        const aids=models.map((m,i)=>{const part=plan.components[refs.indexOf(i)],aid=id();
          candidate.assets.push({id:aid,kind:'prop',name:part.name,description:'可选 Sculta '+result.engineVersion+' · 原始参数化组件',reference:m.script.slice(0,2500),image:'',model:m.model,modelSize:{width:part.width,height:part.height,depth:part.depth}});return aid;});
        const wasEmpty=!next.objects.length;
        next.room={width:Math.max(wasEmpty?0:next.room.width,plan.room.width),depth:Math.max(wasEmpty?0:next.room.depth,plan.room.depth)};
        next.sceneId=sceneId;next.refs=[...new Set([...next.refs,sceneId,...aids])];
        const added=plan.components.map((p,i)=>({id:id(),assetId:aids[refs[i]]||'',name:p.name,kind:'prop',x:p.x,y:p.y,width:p.width,depth:p.depth,height:p.height,elevation:p.elevation||0,angle:p.angle,shape:aids[refs[i]]?'model':window.SceneBuilder.nativeShape(p.shape),color:window.SceneBuilder.COLORS[p.color]}));
        next.objects.push(...added);next.staged=true;
        if(wasEmpty){next.sample=false;next.camera={...next.camera,x:plan.room.width*.5,y:plan.room.depth*.94,tx:plan.room.width*.5,ty:plan.room.depth*.38,lens:24,height:1.65,pitch:5};next.motion=[];next.motionPath='linear';next.motionFollow='none';next.motionTarget='';}
        candidate.shots[shotId]=next;
        if(new TextEncoder().encode(JSON.stringify(candidate)).length>15*1024*1024){setMessage('新增模型会超过制作资料存储预算。未修改当前镜头。','warn');return false;}
        doc=candidate;selected='camera';changed();renderPanel();setMessage(`已加入 ${added.length} 个可独立编辑的${models.length?' Sculta 模型':'几何占位组件'}。`,'ok');return true;
      },
      exportTimeline:()=>{const shots=current()?.seg.shots||[];if(order)return setMessage('请先应用或取消草拟的调序，再导出时间轴','warn');download(new Blob([JSON.stringify(window.PrevisLogic.otio(shots,doc),null,2)],{type:'application/json'}),`${current()?.seg.seg_code||'segment'}-planning.otio`);setMessage('已导出分镜规划 OTIO，需在剪辑软件中绑定实际素材','ok');}
    });
  }
  function ensureShot(){return !!current();}
  function noShot(){panel.innerHTML='<p class="ps-muted">当前项目没有镜头。请先在原工作台添加镜头。</p>';}
  function objectOptions(r,value,placeholder){return opt('',placeholder,!value)+r.objects.filter(o=>o.kind==='character').map(o=>opt(o.id,objectName(o),o.id===value)).join('');}
  function renderStage(){
    if(!ensureShot())return noShot();const r=record();const c=r.camera;
    panel.innerHTML=`<div class="ps-stage-top"><section class="ps-card"><div class="ps-title"><h3>场景平面图</h3><span class="ps-muted">单位：米</span>${btn('demo-stage','载入示例')}${btn('copy-stage','沿用上一镜')}</div>
        ${r.sample?`<p class="ps-callout" data-level="warn">当前为演示调度：不会写入正式提示词。${btn('adopt-stage','采用为本镜调度')}</p>`:''}
        <canvas id="psMap" width="800" height="500" aria-label="场景平面图：拖动蓝色摄影机、黄色瞄准点、人物或道具"></canvas>
        <p class="ps-muted ps-help">拖动摄影机改变位置，拖动黄色取景点改变朝向；点击并拖动人物／道具可调度。键盘用户可用下方数值输入。</p>
        <div class="ps-grid ps-room">${input('场宽','room.width',r.room.width,'number','min="2" max="100" step="0.5"')}${input('场深','room.depth',r.room.depth,'number','min="2" max="100" step="0.5"')}<label class="ps-field">场景资产<select data-path="sceneId">${assetsOf('scene',r.sceneId)}</select></label></div>
        <div class="ps-row"><select id="psStageAsset" aria-label="添加已有素材">${opt('','选择人物或道具资产',true)}${doc.assets.filter(a=>['character','prop'].includes(a.kind)).map(a=>opt(a.id,`${kinds[a.kind]} · ${a.name}`,false)).join('')}</select>${btn('add-stage-asset','添加资产')}${btn('add-person','+ 人物')}${btn('add-prop','+ 道具')}</div>
        <div class="ps-object-list">${r.objects.map((o,i)=>`<button type="button" class="ps-object ${selected===o.id?'active':''}" data-obj="${E(o.id)}"><span style="--object-color:${colors[i%colors.length]}"></span>${E(objectName(o))}</button>`).join('')}</div>
        <div id="psObjectEditor"></div></section>
      <section class="ps-card"><div class="ps-title"><h3>摄影机实时取景</h3><span id="psFov" class="ps-muted"></span></div><canvas id="psPreview" width="800" height="500" aria-label="模拟透视取景画面"></canvas>
        <p class="ps-muted ps-help">透视构图示意：不是 AI 生图或真实成片。人物为示意模型，不模拟真实服装、遮挡材质和灯光。</p><div id="psVisible" class="ps-visible"></div>
        <div class="ps-grid ps-camera-grid">${input('机位 X','camera.x',fmt(c.x),'number',`min="0" max="${r.room.width}" step="0.1"`)}${input('机位 Y','camera.y',fmt(c.y),'number',`min="0" max="${r.room.depth}" step="0.1"`)}${input('瞄准 X','camera.tx',fmt(c.tx),'number',`min="0" max="${r.room.width}" step="0.1"`)}${input('瞄准 Y','camera.ty',fmt(c.ty),'number',`min="0" max="${r.room.depth}" step="0.1"`)}
        <label class="ps-field">焦距 <output id="psLensValue">${c.lens}mm</output><input aria-label="焦距" type="range" min="10" max="200" step="1" value="${c.lens}" data-range="camera.lens"></label>
        <label class="ps-field">机高 <output id="psHeightValue">${fmt(c.height)}m</output><input aria-label="机高" type="range" min="0.1" max="20" step="0.1" value="${c.height}" data-range="camera.height"></label>
        <label class="ps-field">俯仰 <output id="psPitchValue">${c.pitch}°</output><input aria-label="俯仰" type="range" min="-75" max="75" step="1" value="${c.pitch}" data-range="camera.pitch"></label>
        <label class="ps-field">画幅<select data-path="camera.aspect">${Object.keys(G.ASPECTS).map(x=>opt(x,x,x===c.aspect)).join('')}</select></label></div>
        <div class="ps-row ps-lenses">${[24,35,50,85].map(n=>`<button type="button" class="ps-btn" data-lens="${n}">${n}mm</button>`).join('')}</div>
        <div class="ps-grid ps-axis"><label class="ps-field">轴线人物 A<select data-axis="0">${objectOptions(r,r.axis[0],'选择 A')}</select></label><label class="ps-field">轴线人物 B<select data-axis="1">${objectOptions(r,r.axis[1],'选择 B')}</select></label></div><div id="psAxisInfo" role="status" class="ps-callout"></div>
        <label class="ps-field">与上一镜的关系<select data-path="transition">${options({unknown:'未确认',continuous:'连续时空 / 同一场景',reset:'时间跳跃 / 场景转换'},r.transition)}</select></label>
      </section></div>`;
    renderObjectEditor();wireMap();drawStage();
  }
  function renderObjectEditor(){const root=panel.querySelector('#psObjectEditor');if(!root)return;const r=record(),o=r.objects.find(x=>x.id===selected);root.innerHTML=!o?'<p class="ps-muted">选择人物或道具可输入位置、尺寸及朝向。</p>':`<div class="ps-object-editor"><div class="ps-title"><strong>${E(objectName(o))}</strong>${btn('remove-object','移除')}</div><div class="ps-grid">${input('名称','object.name',o.name)}${input('X','object.x',fmt(o.x),'number',`min="0" max="${r.room.width}" step="0.1"`)}${input('Y','object.y',fmt(o.y),'number',`min="0" max="${r.room.depth}" step="0.1"`)}${input('高度 m','object.height',o.height,'number','min=".05" max="20" step="0.05"')}${input('宽度 m','object.width',o.width,'number','min=".05" max="20" step="0.05"')}${input('深度 m','object.depth',o.depth,'number','min=".05" max="20" step="0.05"')}${input('朝向 °（0=右，90=下）','object.angle',o.angle,'number','min="-360" max="360" step="5"')}</div></div>`;}
  function mapTransform(r){const w=800,h=500,p=40,s=Math.min((w-p*2)/r.room.width,(h-p*2)/r.room.depth);return {s,ox:(w-r.room.width*s)/2,oy:(h-r.room.depth*s)/2};}
  function mapXY(x,y,m){return [m.ox+x*m.s,m.oy+y*m.s];}
  function line(ctx,a,b,color,width=1,dash=[]){ctx.beginPath();ctx.setLineDash(dash);ctx.strokeStyle=color;ctx.lineWidth=width;ctx.moveTo(...a);ctx.lineTo(...b);ctx.stroke();ctx.setLineDash([]);}
  function circle(ctx,x,y,r,fill,stroke){ctx.beginPath();ctx.arc(x,y,r,0,2*Math.PI);if(fill){ctx.fillStyle=fill;ctx.fill();}if(stroke){ctx.strokeStyle=stroke;ctx.lineWidth=2;ctx.stroke();}}
  function label(ctx,text,x,y,color='#f0f3f8',align='left'){ctx.font='13px system-ui,sans-serif';ctx.textAlign=align;ctx.fillStyle=color;ctx.fillText(text,x,y);}
  function drawMap(r){
    const canvas=panel.querySelector('#psMap');if(!canvas)return;const ctx=canvas.getContext('2d'),m=mapTransform(r),c=r.camera;
    ctx.clearRect(0,0,800,500);ctx.fillStyle='#0b121d';ctx.fillRect(0,0,800,500);ctx.fillStyle='#172333';ctx.fillRect(m.ox,m.oy,r.room.width*m.s,r.room.depth*m.s);
    const step=Math.max(1,Math.ceil(Math.max(r.room.width,r.room.depth)/20));
    for(let x=0;x<=r.room.width;x+=step)line(ctx,mapXY(x,0,m),mapXY(x,r.room.depth,m),'#2e4356');
    for(let y=0;y<=r.room.depth;y+=step)line(ctx,mapXY(0,y,m),mapXY(r.room.width,y,m),'#2e4356');
    ctx.strokeStyle='#7590a7';ctx.lineWidth=1.5;ctx.strokeRect(m.ox,m.oy,r.room.width*m.s,r.room.depth*m.s);
    label(ctx,`${r.room.width}m × ${r.room.depth}m`,m.ox,m.oy-12,'#9aaec3');
    const axis=G.axisInfo(r);if(axis){const dx=axis.b.x-axis.a.x,dy=axis.b.y-axis.a.y,l=Math.hypot(dx,dy),len=Math.max(r.room.width,r.room.depth)*2;ctx.save();ctx.beginPath();ctx.rect(m.ox,m.oy,r.room.width*m.s,r.room.depth*m.s);ctx.clip();line(ctx,mapXY(axis.a.x-dx/l*len,axis.a.y-dy/l*len,m),mapXY(axis.b.x+dx/l*len,axis.b.y+dy/l*len,m),'#f87171',2,[8,5]);ctx.restore();}
    const cone=G.cone(c,Math.hypot(r.room.width,r.room.depth)*1.2);ctx.save();ctx.beginPath();ctx.rect(m.ox,m.oy,r.room.width*m.s,r.room.depth*m.s);ctx.clip();ctx.beginPath();cone.forEach((p,i)=>{const q=mapXY(...p,m);i?ctx.lineTo(...q):ctx.moveTo(...q);});ctx.closePath();ctx.fillStyle='#3eb8e52a';ctx.fill();ctx.strokeStyle='#40b9ea70';ctx.lineWidth=1.5;ctx.stroke();ctx.restore();
    line(ctx,mapXY(c.x,c.y,m),mapXY(c.tx,c.ty,m),'#f5ca68',1.5,[6,5]);
    r.objects.forEach((o,i)=>{const [x,y]=mapXY(o.x,o.y,m),color=colors[i%colors.length],a=G.rad(o.angle);ctx.save();ctx.translate(x,y);ctx.rotate(a);if(o.kind==='prop'){ctx.fillStyle=color+'60';ctx.strokeStyle=color;ctx.lineWidth=selected===o.id?3:1.5;ctx.fillRect(-o.depth*m.s/2,-o.width*m.s/2,o.depth*m.s,o.width*m.s);ctx.strokeRect(-o.depth*m.s/2,-o.width*m.s/2,o.depth*m.s,o.width*m.s);}else{circle(ctx,0,0,Math.max(10,o.width*m.s/2),color+'a0',selected===o.id?'#fff':color);line(ctx,[0,0],[Math.max(16,o.width*m.s/2+8),0],'#f4f7fc',2);}ctx.restore();label(ctx,objectName(o),x+12,y-14,color);});
    const [cx,cy]=mapXY(c.x,c.y,m),[tx,ty]=mapXY(c.tx,c.ty,m),yaw=G.basis(c).yaw;
    circle(ctx,tx,ty,7,'#efbf58','#fff');label(ctx,'瞄准点',tx+11,ty+4,'#ffcf76');ctx.save();ctx.translate(cx,cy);ctx.rotate(yaw);ctx.fillStyle='#48bcea';ctx.strokeStyle=selected==='camera'?'white':'#b4e8ff';ctx.lineWidth=2;ctx.fillRect(-12,-10,23,20);ctx.strokeRect(-12,-10,23,20);ctx.beginPath();ctx.moveTo(11,-5);ctx.lineTo(21,-10);ctx.lineTo(21,10);ctx.lineTo(11,5);ctx.closePath();ctx.fill();ctx.restore();label(ctx,'摄影机',cx-10,cy+26,'#84e0ff','center');
  }
  function drawPreview(r){
    const canvas=panel.querySelector('#psPreview');if(!canvas)return;const ctx=canvas.getContext('2d'),c=r.camera,b=G.basis(c);let w=778,h=w/b.aspect;if(h>468){h=468;w=h*b.aspect;}const ox=(800-w)/2,oy=(500-h)/2;
    ctx.clearRect(0,0,800,500);ctx.fillStyle='#060b13';ctx.fillRect(0,0,800,500);ctx.save();ctx.translate(ox,oy);ctx.beginPath();ctx.rect(0,0,w,h);ctx.clip();const bg=ctx.createLinearGradient(0,0,0,h);bg.addColorStop(0,'#394f65');bg.addColorStop(1,'#182638');ctx.fillStyle=bg;ctx.fillRect(0,0,w,h);
    const project=p=>G.project(p,c,w,h,b),seg=(a,z,color,width=1)=>{const pair=G.projectLine(a,z,c,w,h,b);if(pair)line(ctx,[pair[0].x,pair[0].y],[pair[1].x,pair[1].y],color,width);};
    const step=Math.max(.5,Math.ceil(Math.max(r.room.width,r.room.depth)/20));for(let x=0;x<=r.room.width;x+=step)seg([x,0,0],[x,r.room.depth,0],'#65788c80');for(let y=0;y<=r.room.depth;y+=step)seg([0,y,0],[r.room.width,y,0],'#65788c80');
    const corners=[[0,0],[r.room.width,0],[r.room.width,r.room.depth],[0,r.room.depth]];corners.forEach((p,i)=>{const q=corners[(i+1)%4];seg([...p,0],[...q,0],'#889bb3',1.4);seg([...p,0],[...p,3],'#889bb3');seg([...p,3],[...q,3],'#889bb3');});
    const visible=[];
    const ordered=r.objects.map((o,i)=>({o,i,z:G.cameraSpace([o.x,o.y,o.height/2],c,b)[2]})).sort((a,b)=>b.z-a.z);
    function polygon(points,fill,stroke){const pts=points.map(project);if(pts.some(p=>!p))return;ctx.beginPath();pts.forEach((p,i)=>i?ctx.lineTo(p.x,p.y):ctx.moveTo(p.x,p.y));ctx.closePath();ctx.fillStyle=fill;ctx.fill();if(stroke){ctx.strokeStyle=stroke;ctx.stroke();}}
    for(const {o,i,z} of ordered){
      const color=colors[i%colors.length],feet=project([o.x,o.y,0]),head=project([o.x,o.y,o.height]),center=project([o.x,o.y,o.height*.55]);if(z<.08||!center){visible.push({name:objectName(o),text:'机后',level:'muted'});continue;}
      let bounds=[];
      if(o.kind==='character'){
        const angle=G.rad(o.angle),rr=[-Math.sin(angle),Math.cos(angle)],hh=o.height,aw=o.width/2,point=(side,height)=>[o.x+rr[0]*side,o.y+rr[1]*side,height];
        const top=point(0,hh),neck=point(0,hh*.81),hips=point(0,hh*.47),left=point(-aw,hh*.77),right=point(aw,hh*.77),footL=point(-aw*.55,0),footR=point(aw*.55,0);
        bounds=[head,feet,project(left),project(right)].filter(Boolean);
        polygon([left,right,point(aw*.6,hh*.45),point(-aw*.6,hh*.45)],color+'e8','#e7edf7');
        const hpt=project(point(0,hh*.90));if(hpt){const radius=G.clamp(hpt.scale*hh*.10,3,Math.max(w,h)*1.5);circle(ctx,hpt.x,hpt.y,radius,color,'#e0e9f5');const a=G.rad(o.angle),facing=project([o.x+Math.cos(a)*.15,o.y+Math.sin(a)*.15,hh*.90]);if(facing&&G.facing(c,o)!=='背面'){line(ctx,[hpt.x,hpt.y],[facing.x,facing.y],'#25344a',2);if(G.facing(c,o)==='正面'){circle(ctx,hpt.x-radius*.25,hpt.y-radius*.15,Math.max(1,radius*.07),'#25344a');circle(ctx,hpt.x+radius*.25,hpt.y-radius*.15,Math.max(1,radius*.07),'#25344a');}}}
        seg(neck,hips,color,Math.max(2,Math.min(8,center.scale*.07)));seg(left,point(-aw*1.15,hh*.43),color,Math.max(2,Math.min(12,center.scale*.07)));seg(right,point(aw*1.15,hh*.43),color,Math.max(2,Math.min(12,center.scale*.07)));seg(hips,footL,color,Math.max(2,Math.min(15,center.scale*.10)));seg(hips,footR,color,Math.max(2,Math.min(15,center.scale*.10)));
      }else{
        const a=G.rad(o.angle),d=[Math.cos(a),Math.sin(a)],s=[-d[1],d[0]],base=[[-1,-1],[1,-1],[1,1],[-1,1]].map(([i,j])=>[o.x+d[0]*i*o.depth/2+s[0]*j*o.width/2,o.y+d[1]*i*o.depth/2+s[1]*j*o.width/2,0]);const top=base.map(p=>[p[0],p[1],o.height]);bounds=[...base,...top].map(project).filter(Boolean);const faces=base.map((p,i)=>{const j=(i+1)%4;return [p,base[j],top[j],top[i]];});faces.sort((a,z)=>{const avg=f=>f.reduce((sum,p)=>sum+G.cameraSpace(p,c,b)[2],0)/f.length;return avg(z)-avg(a);});faces.forEach(f=>polygon(f,color+'88',color));polygon(top,color+'cc',color);
      }
      const xs=bounds.map(p=>p.x),ys=bounds.map(p=>p.y),lowX=Math.min(...xs),highX=Math.max(...xs),lowY=Math.min(...ys),highY=Math.max(...ys),inFrame=bounds.length&&highX>=0&&lowX<=w&&highY>=0&&lowY<=h;
      if(inFrame){const partial=lowX<0||highX>w||lowY<0||highY>h;const position=center.x<w/3?'画面左':center.x>w*2/3?'画面右':'画面中';visible.push({name:objectName(o),text:`${position} · ${o.kind==='character'?G.facing(c,o)+' · ':''}${partial?'部分出框':'框内'} · ${fmt(z)}m`,level:partial?'warn':'ok'});label(ctx,objectName(o),G.clamp(center.x,22,w-22),G.clamp((head?.y??center.y)-10,17,h-8),color,'center');}else visible.push({name:objectName(o),text:'框外',level:'muted'});
    }
    ctx.strokeStyle='#d5dfed33';ctx.lineWidth=1;for(const x of [w/3,2*w/3])line(ctx,[x,0],[x,h],'#d5dfed33',1,[4,4]);for(const y of [h/3,2*h/3])line(ctx,[0,y],[w,y],'#d5dfed33',1,[4,4]);ctx.restore();ctx.strokeStyle='#4a6b84';ctx.strokeRect(ox,oy,w,h);
    const vfov=2*Math.atan(Math.tan(b.hfov/2)/b.aspect);panel.querySelector('#psFov').textContent=`${c.aspect} · 水平 ${fmt(G.deg(b.hfov))}° / 垂直 ${fmt(G.deg(vfov))}°`;
    panel.querySelector('#psVisible').innerHTML=(b.coincident?'<span class="ps-chip warn">机位与瞄准点重合，请调整</span>':'')+visible.map(v=>`<span class="ps-chip ${v.level}">${E(v.name)}：${E(v.text)}</span>`).join('');
  }
  function drawStage(){if(tab!=='stage'||!panel.querySelector('#psMap'))return;const r=record();drawMap(r);drawPreview(r);const a=G.axisReview(r,prevRecord());const status=panel.querySelector('#psAxisInfo');status.textContent=a.text;status.dataset.level=a.level;const c=r.camera;for(const [path,v] of Object.entries({'camera.x':c.x,'camera.y':c.y,'camera.tx':c.tx,'camera.ty':c.ty})){const el=panel.querySelector(`[data-path="${path}"]`);if(el&&el!==document.activeElement)el.value=fmt(v);}for(const [sel,v] of [['#psLensValue',c.lens+'mm'],['#psHeightValue',fmt(c.height)+'m'],['#psPitchValue',c.pitch+'°']])panel.querySelector(sel).textContent=v;}
  function wireMap(){
    const canvas=panel.querySelector('#psMap');
    function pos(e){const box=canvas.getBoundingClientRect();return [(e.clientX-box.left)/box.width*800,(e.clientY-box.top)/box.height*500];}
    canvas.addEventListener('pointerdown',e=>{if(e.button!==0)return;const r=record(),m=mapTransform(r),p=pos(e);const targets=[{id:'camera',x:r.camera.x,y:r.camera.y},{id:'aim',x:r.camera.tx,y:r.camera.ty},...r.objects];const hit=targets.map(o=>({...o,d:Math.hypot(p[0]-mapXY(o.x,o.y,m)[0],p[1]-mapXY(o.x,o.y,m)[1])})).filter(o=>o.d<=Math.max(16,o.width?Math.min(32,o.width*m.s/2):16)).sort((a,b)=>a.d-b.d)[0];if(!hit)return;e.preventDefault();record(true);selected=hit.id;drag={id:hit.id,pointer:e.pointerId,offsetX:p[0]-mapXY(hit.x,hit.y,m)[0],offsetY:p[1]-mapXY(hit.x,hit.y,m)[1],moved:false};canvas.setPointerCapture(e.pointerId);canvas.classList.add('dragging');renderObjectEditor();drawStage();});
    canvas.addEventListener('pointermove',e=>{if(!drag||drag.pointer!==e.pointerId)return;const r=record(true),m=mapTransform(r),[px,py]=pos(e),x=G.clamp((px-drag.offsetX-m.ox)/m.s,0,r.room.width),y=G.clamp((py-drag.offsetY-m.oy)/m.s,0,r.room.depth);const d=drag.id;if(d==='camera'){r.camera.x=x;r.camera.y=y;}else if(d==='aim'){r.camera.tx=x;r.camera.ty=y;}else {const obj=r.objects.find(o=>o.id===d);if(obj){obj.x=x;obj.y=y;}}r.staged=true;drag.moved=true;drawStage();const obj=r.objects.find(o=>o.id===d);if(obj){for(const key of ['x','y']){const el=panel.querySelector(`[data-path="object.${key}"]`);if(el)el.value=fmt(obj[key]);}}});
    const finish=e=>{if(!drag||drag.pointer!==e.pointerId)return;const moved=drag.moved;drag=null;canvas.classList.remove('dragging');if(moved)changed();if(canvas.hasPointerCapture(e.pointerId))canvas.releasePointerCapture(e.pointerId);};
    canvas.addEventListener('pointerup',finish);canvas.addEventListener('pointercancel',finish);canvas.addEventListener('lostpointercapture',finish);
  }
  function addObject(kind,aid='',name=''){const r=record(true);if(r.objects.length>=100)return setMessage('每镜最多100个人物或道具','warn');const a=asset(aid),o={id:id(),assetId:aid,name:name||a?.name||(kind==='character'?'人物 '+(r.objects.length+1):'道具 '+(r.objects.length+1)),kind,x:r.room.width*.5+Math.min(r.room.width*.2,r.objects.length*.4),y:r.room.depth*.4,height:kind==='character'?1.7:1,width:kind==='character'?.5:1,depth:kind==='character'?.35:.7,angle:90};if(kind==='prop'){o.shape=a?.model?'model':'box';if(a?.modelSize)Object.assign(o,a.modelSize);}r.objects.push(o);r.staged=true;if(aid&&!r.refs.includes(aid))r.refs.push(aid);selected=o.id;changed();renderPanel();}
  function demoStage(){const r=record(true);if(r.objects.length&&!confirm('示例会替换本镜的调度图，但不改原分镜。继续？'))return;const a={id:id(),assetId:'',name:'人物 A',kind:'character',x:5,y:3,height:1.7,width:.5,depth:.35,angle:0},b={...a,id:id(),name:'人物 B',x:7,angle:180},p={...a,id:id(),name:'桌子',kind:'prop',x:6,y:2.2,height:.85,width:1.8,depth:.8,angle:0,shape:'table'};r.room={width:12,depth:8};r.camera={x:3.5,y:6.5,tx:6,ty:3,height:1.55,pitch:3,lens:35,aspect:'16:9'};r.objects=[a,b,p];r.motion=[];r.motionPath='linear';r.motionFollow='none';r.motionTarget='';r.motionEase='linear';r.light='studio';r.axis=[a.id,b.id];r.sample=true;r.staged=true;selected='camera';changed();renderPanel();}
  function copyStage(){const p=prevRecord();if(!p){setMessage('上一镜没有调度记录','warn');return;}const r=record(true);if(r.objects.length&&!confirm('复制上一镜的场地、摄影机、人物和轴线到本镜？'))return;const end=p.motion?.length?window.PrevisLogic.sample(p,1):p;for(const key of ['room','camera','objects','axis','sceneId'])r[key]=G.copy(end[key]);r.motion=[];r.motionPath='linear';r.motionFollow='none';r.motionTarget='';r.motionEase=p.motionEase||'linear';r.light=p.light||'studio';r.sample=Boolean(p.sample);r.staged=Boolean(p.staged||p.objects.length);r.refs=[...new Set([...r.refs,...r.objects.map(o=>o.assetId).filter(Boolean),r.sceneId].filter(Boolean))];selected='camera';changed();renderPanel();}
  function renderAssets(){
    const r=record(),p=prevRecord();
    const refs=ensureShot()?`<section class="ps-card"><div class="ps-title"><h3>本镜参考素材</h3><span class="ps-muted">选择后随提示词列出编号</span></div><div class="ps-ref-grid">${doc.assets.map(a=>`<label class="ps-ref"><input type="checkbox" data-ref="${E(a.id)}" ${r.refs.includes(a.id)?'checked':''}><span>${E(kinds[a.kind])} · ${E(a.name||'未命名')}</span></label>`).join('')||'<p class="ps-muted">先在下方新增素材。</p>'}</div></section>`:'';
    const frame=(key,name,img)=>`<div class="ps-frame"><div class="ps-title"><strong>${name}</strong>${fileInput(key,'选择图片')}${img?btn('clear-'+key,'清除'):''}</div>${safeImage(img)?`<img src="${E(img)}" alt="${name}">`:'<div class="ps-placeholder">尚未关联图片</div>'}</div>`;
    const continuity=ensureShot()?`<section class="ps-card"><div class="ps-title"><h3>首尾帧衔接</h3>${btn('copy-last-frame','上一镜末帧设为本镜首帧')}</div><div class="ps-frame-grid">${frame('firstFrame','本镜首帧',r.firstFrame)}${frame('lastFrame','本镜末帧',r.lastFrame)}${frame('previous','上一镜末帧（参考）',p?.lastFrame||'').replace(/<label class="ps-btn ps-file">[\s\S]*?<\/label>/,'').replace(/<button[^>]*data-act="clear-previous"[^>]*>.*?<\/button>/,'')}</div>${textarea('衔接和动作延续说明','frameNote',r.frameNote,'比如：上一镜最后抬手，本镜接抬手动作，不重演。')}</section>
      <section class="ps-card"><div class="ps-title"><h3>人物起止状态</h3>${btn('carry-states','从上一镜结束状态接入')}</div><label class="ps-field">与上一镜关系<select data-path="transition">${options({unknown:'未确认',continuous:'连续时空 / 同一场景',reset:'时间跳跃 / 场景转换'},r.transition)}</select></label><div class="ps-row"><select id="psStateAsset" aria-label="添加人物状态">${assetsOf('character','','选择人物')}</select>${btn('add-state','添加人物状态')}</div>${Object.entries(r.states).map(([aid,st])=>`<article class="ps-state"><div class="ps-title"><strong>${E(asset(aid)?.name||aid)}</strong><button type="button" class="ps-btn" data-remove-state="${E(aid)}">移除状态</button></div><div class="ps-state-grid"><strong>状态</strong><strong>镜头开始</strong><strong>镜头结束</strong>${Object.entries(G.STATE_FIELDS).map(([key,label])=>`<span>${E(label)}</span><input aria-label="${E(asset(aid)?.name+'开始'+label)}" data-state="${E(aid)}:start:${key}" value="${E(st.start?.[key]||'')}"><input aria-label="${E(asset(aid)?.name+'结束'+label)}" data-state="${E(aid)}:end:${key}" value="${E(st.end?.[key]||'')}">`).join('')}</div></article>`).join('')||'<p class="ps-muted">仅填写已确认状态。空白代表未知，不会被当成一致或冲突。</p>'}</section>`:'';
    panel.innerHTML=`<div class="ps-two"><div>${refs}${continuity}</div><section class="ps-card"><div class="ps-title"><h3>项目素材库</h3><span class="ps-muted">仅本地保存</span></div><div class="ps-row"><select id="psNewAssetKind" aria-label="素材类型">${options(kinds,'character')}</select><input id="psNewAssetName" placeholder="资产名称，例如许长安" aria-label="资产名称">${btn('new-asset','+ 新增')}</div><p class="ps-muted">支持 PNG/JPEG/WebP 参考图，每张 ≤1 MiB；声音使用文件名／素材编号记录。原始素材不移动、不上传到模型。制作资料总容量 16 MiB。</p>${doc.assets.map(a=>`<article class="ps-asset"><div class="ps-title"><span class="ps-chip">${E(kinds[a.kind])}</span><strong>${E(a.name||'未命名')}</strong><button type="button" class="ps-btn" data-delete-asset="${E(a.id)}">删除</button></div><div class="ps-asset-inner">${safeImage(a.image)?`<img src="${E(a.image)}" alt="${E(a.name)}">`:'<div class="ps-placeholder">参考图</div>'}<div><label class="ps-field">名称<input data-asset="${E(a.id)}:name" value="${E(a.name)}"></label><label class="ps-field">文件名 / 引用号<input data-asset="${E(a.id)}:reference" value="${E(a.reference)}"></label><label class="ps-field">角色／素材描述<textarea data-asset="${E(a.id)}:description" rows="3">${E(a.description)}</textarea></label><div class="ps-row">${fileInput('asset','关联参考图',a.id)}${a.image?`<button class="ps-btn" type="button" data-clear-asset-image="${E(a.id)}">清除图</button>`:''}</div></div></div></article>`).join('')||'<div class="ps-placeholder">暂无素材。可先建立人物、场景、道具。</div>'}</section></div>`;
  }
  function renderTimeline(){
    if(!ensureShot())return noShot();const cur=current(),actual=cur.seg.shots||[],r=record();if(order&&order.segId!==cur.seg.id)order=null;const rows=(order?order.ids:actual.map(s=>s.id)).map(sid=>actual.find(s=>s.id===sid)).filter(Boolean);const total=rows.reduce((s,sh)=>s+G.plannedDuration(sh,doc.shots[sh.id]),0);let t=0;
    panel.innerHTML=`<section class="ps-card"><div class="ps-title"><h3>${E(cur.ep.ep_number)} · ${E(cur.seg.seg_code)} 时间轴</h3><span class="ps-chip">${fmt(total)} 秒 · 规划时长</span>${order?btn('apply-order','应用镜头顺序','ps-primary')+btn('discard-order','撤销调序'):''}</div><p class="ps-muted">拖动镜头卡片或用箭头调整顺序。只有点击“应用镜头顺序”才修改原分镜；时长是独立计划值，不改变已核定口播和锁定时长。</p><div class="ps-timeline">${rows.map((sh,i)=>{const d=G.plannedDuration(sh,doc.shots[sh.id]),start=t;t+=d;return `<div class="ps-clip ${shotId===sh.id?'active':''}" draggable="true" data-clip="${E(sh.id)}" style="flex-basis:${Math.max(145,total?d/total*900:145)}px"><button class="ps-clip-title" type="button" data-pick="${E(sh.id)}">镜 ${E(sh.shot_code)} ${sh.locked?'🔒':''}<span>${fmt(start)}–${fmt(t)}s</span></button><span class="ps-clip-caption">${E(sh.subject_action||'空镜')}</span><label>规划秒数 <input type="number" min=".1" max="90" step=".1" data-duration="${E(sh.id)}" value="${E(doc.shots[sh.id]?.duration??d??'')}"></label><div class="ps-row"><button class="ps-btn" type="button" data-move="${E(sh.id)}:-1" ${i===0?'disabled':''}>←</button><button class="ps-btn" type="button" data-move="${E(sh.id)}:1" ${i===rows.length-1?'disabled':''}>→</button><button class="ps-btn" type="button" data-clear-duration="${E(sh.id)}">原时长</button></div></div>`;}).join('')}</div>${order?'<p class="ps-callout" data-level="warn">当前顺序为草稿；请应用或撤销。提示词仍按已保存的原分镜输出。</p>':''}</section>
    <div class="ps-two"><section class="ps-card"><h3>视频生成提示词</h3><p class="ps-muted">基于当前分镜、已确认对白、关联素材和调度。不会调用模型，也不会自动修改剧本。Seedance 格式是手动粘贴模板，不代表官方接口。</p><div class="ps-row"><label>范围 <select id="psPromptScope"><option value="segment">当前整段</option><option value="shot">当前单镜</option></select></label><label>模板 <select id="psPromptMode"><option value="seedance">Seedance</option><option value="generic">通用视频</option></select></label></div><label class="ps-field">本镜导演补充<textarea data-path="note" rows="3">${E(r.note)}</textarea></label><div class="ps-row">${btn('refresh-prompt','重新生成','ps-primary')}${btn('copy-prompt','复制')}${btn('save-prompt','下载文本')}</div><textarea class="ps-prompt" id="psPrompt" aria-label="视频提示词预览" readonly></textarea></section><section class="ps-card"><h3>核对本镜原分镜</h3><p class="ps-muted">下列原有字段仅供参考，不会被调度方案覆盖。</p><dl class="ps-dl">${[['画面',cur.shot.subject_action],['景别',cur.shot.shot_size],['机位',cur.shot.camera_position],['角度',cur.shot.angle],['运镜',cur.shot.camera_move],['对白',cur.shot.dialogue_text],['灯光',cur.shot.lighting]].map(([k,v])=>`<dt>${k}</dt><dd>${E(v||'未填写')}</dd>`).join('')}</dl></section></div>`;
    wireTimeline();refreshPrompt();
  }
  function wireTimeline(){const track=panel.querySelector('.ps-timeline');let from='';track.addEventListener('dragstart',e=>{const clip=e.target.closest('[data-clip]');if(!clip)return;from=clip.dataset.clip;e.dataTransfer.effectAllowed='move';e.dataTransfer.setData('text/plain',from);});track.addEventListener('dragover',e=>{if(from&&e.target.closest('[data-clip]')){e.preventDefault();e.dataTransfer.dropEffect='move';}});track.addEventListener('drop',e=>{const target=e.target.closest('[data-clip]');if(!from||!target)return;e.preventDefault();const ids=timelineIds(),a=ids.indexOf(from),b=ids.indexOf(target.dataset.clip);if(a>=0&&b>=0&&a!==b){ids.splice(b,0,ids.splice(a,1)[0]);setOrder(ids);}from='';});track.addEventListener('dragend',()=>{from='';});}
  const timelineIds=()=>order?order.ids.slice():current().seg.shots.map(s=>s.id);
  function setOrder(ids){const seg=current().seg;order={segId:seg.id,base:order?.base||seg.shots.map(s=>s.id),ids};renderTimeline();}
  async function applyOrder(){if(!order||reorderBusy)return;const target=order;if(!confirm('应用时间轴顺序到原分镜？台词和镜头字段不变，但剪辑顺序改变；请重新检查跨镜衔接。'))return;reorderBusy=true;try{const fresh=await api(`/api/projects/${encodeURIComponent(projectId)}`);const seg=fresh.project.episodes.flatMap(e=>e.segments||[]).find(s=>s.id===target.segId);if(!seg||JSON.stringify(seg.shots.map(s=>s.id))!==JSON.stringify(target.base))throw new Error('原分镜顺序已变化，请关闭制作台刷新后重试');const data=await api(`/api/segments/${encodeURIComponent(target.segId)}/shots/reorder`,{method:'PUT',body:JSON.stringify({shot_ids:target.ids})});replaceSegmentInTree(data.segment);order=null;renderTree();renderCurrentShots();renderSegmentTimingFooter();renderShell();setMessage(data.coverage_warnings?.length?`顺序已更新，需核对口播覆盖：${data.coverage_warnings.join('；')}`:'原分镜镜头顺序已更新',data.coverage_warnings?.length?'warn':'ok');}catch(e){setMessage(`调序失败：${e.message}`,'warn');}finally{reorderBusy=false;}}
  function refreshPrompt(){const el=panel.querySelector('#psPrompt');if(!el||!current())return;const scope=panel.querySelector('#psPromptScope').value,mode=panel.querySelector('#psPromptMode').value;el.value=G.promptForShots(scope==='shot'?[current().shot]:current().seg.shots,doc,mode);}
  function renderReview(){const report=G.continuityReview(flat(),doc);panel.innerHTML=`<div class="ps-two"><section class="ps-card"><div class="ps-title"><h3>跨镜／跨集连续性检查</h3><span class="ps-chip ${report.some(x=>x.level==='warn')?'warn':'ok'}">${report.length} 条需核对</span></div><p class="ps-muted">按实际分镜顺序，比较相邻镜头明确录入的结束／开始状态、同场轴线和首尾帧记录。只提示可能风险，不读取成片，也不推断未填写的事实。</p>${report.map(r=>`<div class="ps-review-row"><span class="ps-chip ${E(r.level)}">${r.level==='warn'?'待核对':'缺少依据'}</span><strong>${E(r.label)}</strong><p>${E(r.text)}</p><button type="button" class="ps-btn" data-review="${E(r.shotId)}">定位制作状态</button></div>`).join('')||'<p class="ps-callout" data-level="ok">暂未发现已录入状态间的明显差异。缺失信息不代表连续性通过。</p>'}</section><section class="ps-card"><div class="ps-title"><h3>伏笔与剧情线索</h3>${btn('new-thread','+ 新建线索','ps-primary')}</div><p class="ps-muted">人工记录埋设、预计回收和完成状态，不由模型擅自改剧情。</p>${doc.threads.map(t=>`<article class="ps-asset"><div class="ps-title"><strong>${E(t.title||'未命名线索')}</strong><button type="button" class="ps-btn" data-delete-thread="${E(t.id)}">删除</button></div><label class="ps-field">线索名称<input data-thread="${E(t.id)}:title" value="${E(t.title)}"></label><label class="ps-field">埋设集/段<input data-thread="${E(t.id)}:setup" value="${E(t.setup)}" placeholder="例如第1集雪地序章"></label><label class="ps-field">预计回收集/段<input data-thread="${E(t.id)}:payoff" value="${E(t.payoff)}"></label><label class="ps-field">状态<select data-thread="${E(t.id)}:status">${options(threadStatuses,t.status)}</select></label><label class="ps-field">约束或原文依据<textarea data-thread="${E(t.id)}:note" rows="3">${E(t.note)}</textarea></label></article>`).join('')||'<p class="ps-muted">暂无线索。</p>'}</section></div>`;}
  function renderCost(){const summary=G.productionSummary(flat(),doc),r=record();panel.innerHTML=`<section class="ps-card"><div class="ps-title"><h3>项目制作台账</h3><label>统一计费单位<select data-currency ${summary.attempts?'disabled':''}>${options({CNY:'人民币 CNY',USD:'美元 USD',EUR:'欧元 EUR',JPY:'日元 JPY',credits:'积分'},doc.currency)}</select></label></div><div class="ps-metrics">${[['镜头验收',`${summary.done}/${summary.totalShots}`],['生成记录',summary.attempts],['记录成本',`${fmt(summary.cost)} ${doc.currency}`],['已评估废片率',summary.rejectRate===null?'—':`${fmt(summary.rejectRate*100)}%`]].map(([label,value])=>`<div><span>${E(label)}</span><strong>${E(value)}</strong></div>`).join('')}</div><p class="ps-muted">按手动登记的实际生成记录汇总，不包含未登记费用；未评估记录不计入废片率。登记后不可直接更换币种。</p></section>`+(ensureShot()?`<div class="ps-two"><section class="ps-card"><h3>当前镜头验收</h3><label class="ps-field">制作状态<select data-path="status">${options(statuses,r.status)}</select></label>${textarea('验收意见 / 返工原因','acceptance',r.acceptance,'例如：人物朝向正确，末帧需重新生成。')}<div class="ps-title"><h3>生成尝试记录</h3>${btn('new-attempt','+ 登记一次','ps-primary')}</div>${r.attempts.map(a=>`<article class="ps-attempt"><div class="ps-title"><span>${E(a.date||'未填日期')}</span><button type="button" class="ps-btn" data-delete-attempt="${E(a.id)}">移除</button></div><div class="ps-grid"><label class="ps-field">实际成本 (${E(doc.currency)})<input type="number" min="0" max="1000000" step="0.01" data-attempt="${E(a.id)}:cost" value="${E(a.cost)}"></label><label class="ps-field">结果<select data-attempt="${E(a.id)}:result">${options(results,a.result)}</select></label><label class="ps-field">日期<input type="date" data-attempt="${E(a.id)}:date" value="${E(a.date)}"></label></div><label class="ps-field">模型／备注<input data-attempt="${E(a.id)}:note" value="${E(a.note)}"></label></article>`).join('')||'<p class="ps-muted">暂无实际生成记录。</p>'}</section><section class="ps-card"><h3>分镜制作进度</h3><div class="ps-progress-list">${flat().map(x=>`<button class="ps-progress-row" type="button" data-pick="${E(x.shot.id)}"><span>${E(x.label)}<small>${E((x.shot.subject_action||'').slice(0,60))}</small></span><span class="ps-chip ${doc.shots[x.shot.id]?.status==='accepted'?'ok':''}">${E(statuses[doc.shots[x.shot.id]?.status||'planned'])}</span></button>`).join('')}</div></section></div>`:'');}
  function boundedInput(el,defaultVal){const raw=Number(el.value);if(el.value===''||!Number.isFinite(raw)){el.value=defaultVal;return defaultVal;}return G.clamp(raw,el.min===''?-1e9:Number(el.min),el.max===''?1e9:Number(el.max));}
  function setPath(path,value){const r=record(true),[base,key]=path.split('.');if(['room','camera','object','sceneId'].includes(base))r.staged=true;if(base==='room'){r.room[key]=value;const maxX=r.room.width,maxY=r.room.depth;for(const o of [r.camera,...r.objects]){o.x=G.clamp(o.x,0,maxX);o.y=G.clamp(o.y,0,maxY);}r.camera.tx=G.clamp(r.camera.tx,0,maxX);r.camera.ty=G.clamp(r.camera.ty,0,maxY);}else if(base==='camera')r.camera[key]=value;else if(base==='object'){const o=r.objects.find(x=>x.id===selected);if(o)o[key]=value;}else if(['sceneId','transition','frameNote','note','status','acceptance'].includes(base))r[base]=value;changed();}
  async function loadImage(el){const file=el.files?.[0];if(!file)return;const pid=projectId,sid=shotId,k=el.dataset.upload,aid=el.dataset.id;if(!['image/png','image/jpeg','image/webp'].includes(file.type)||file.size>1024*1024){setMessage('请选择不超过 1 MiB 的 PNG/JPEG/WebP 图片','warn');el.value='';return;}try{const reader=new FileReader();const data=await new Promise((resolve,reject)=>{reader.onload=()=>resolve(reader.result);reader.onerror=reject;reader.readAsDataURL(file);});if(!dialog.open||pid!==projectId||!doc)return;if(!safeImage(data))throw new Error('图片格式无效');if(k==='asset'){const a=asset(aid);if(a)a.image=data;}else if(k==='firstFrame'||k==='lastFrame'){doc.shots[sid]??=G.newShot();doc.shots[sid][k]=data;}changed();renderPanel();}catch(e){setMessage('读取图片失败','warn');}}
  function handleInput(e){const el=e.target;if(!doc||!el.dataset.range)return;const val=boundedInput(el,Number(el.defaultValue));setPath(el.dataset.range,val);drawStage();}
  function handleChange(e){if(!doc)return;const el=e.target,d=el.dataset;
    if(el.id==='psShotSelect')return pickShot(el.value);
    if(['psPromptScope','psPromptMode'].includes(el.id))return refreshPrompt();
    if(d.upload)return loadImage(el);
    if(d.path){const val=el.type==='number'?boundedInput(el,Number(el.defaultValue)):el.value;setPath(d.path,val);if(tab==='stage'){if(d.path.startsWith('room.')||d.path==='object.name')renderStage();else drawStage();}else if(tab==='timeline')refreshPrompt();else if(tab==='cost'&&d.path==='status')renderCost();return;}
    if(d.axis!==undefined){const r=record(true);r.staged=true;const both=[r.axis[0]||'',r.axis[1]||''];both[Number(d.axis)]=el.value;r.axis=[...new Set(both.filter(Boolean))];changed();renderStage();return;}
    if(d.ref){const r=record(true);r.refs=el.checked?[...new Set([...r.refs,d.ref])]:r.refs.filter(x=>x!==d.ref);changed();return;}
    if(d.asset){const [aid,k]=d.asset.split(':'),a=asset(aid);if(a&&['name','reference','description'].includes(k)){a[k]=el.value;changed();if(k==='name')renderAssets();}return;}
    if(d.state){const [aid,phase,key]=d.state.split(':'),r=record(true);if(r.states[aid]&&G.STATE_FIELDS[key]){r.states[aid][phase][key]=el.value;changed();}return;}
    if(d.duration){const r=doc.shots[d.duration]??(doc.shots[d.duration]=G.newShot());r.duration=el.value===''?null:boundedInput(el,G.plannedDuration(current().seg.shots.find(s=>s.id===d.duration),r)||.1);changed();renderTimeline();return;}
    if(d.thread){const [tid,k]=d.thread.split(':'),t=doc.threads.find(t=>t.id===tid);if(t&&['title','setup','payoff','status','note'].includes(k)){t[k]=el.value;changed();if(k==='title'||k==='status')renderReview();}return;}
    if(d.currency!==undefined){if(!G.productionSummary(flat(),doc).attempts){doc.currency=el.value;changed();renderCost();}return;}
    if(d.attempt){const [aid,k]=d.attempt.split(':'),a=record(true).attempts.find(a=>a.id===aid);if(a&&['cost','result','date','note'].includes(k)){a[k]=k==='cost'?boundedInput(el,0):el.value;changed();if(k==='cost'||k==='result'||k==='date')renderCost();}return;}
  }
  function handleClick(e){const b=e.target.closest('button');if(!b||b.disabled)return;const d=b.dataset;
    if(d.act==='close')return close();if(!doc)return;if(d.act==='save')return flush();if(d.act==='backup')return exportBackup();
    if(d.tab){tab=d.tab;renderShell();return;}
    if(d.obj){selected=d.obj;renderStage();return;}
    if(d.lens){record(true).camera.lens=Number(d.lens);record(true).staged=true;changed();renderStage();return;}
    if(d.pick)return pickShot(d.pick);
    if(d.review){tab='assets';if(shotId===d.review)renderShell();else pickShot(d.review);return;}
    if(d.move){const [sid,step]=d.move.split(':'),ids=timelineIds(),idx=ids.indexOf(sid),j=idx+Number(step);if(j>=0&&j<ids.length){ids.splice(j,0,ids.splice(idx,1)[0]);setOrder(ids);}return;}
    if(d.clearDuration){if(doc.shots[d.clearDuration]){doc.shots[d.clearDuration].duration=null;changed();renderTimeline();}return;}
    if(d.deleteAsset){const a=asset(d.deleteAsset);if(a&&confirm(`删除素材「${a.name}」及制作资料中的关联、站位和人物状态？原分镜不会改动。`)){doc.assets=doc.assets.filter(x=>x.id!==a.id);for(const r of Object.values(doc.shots)){r.refs=r.refs.filter(x=>x!==a.id);const removed=r.objects.filter(x=>x.assetId===a.id).map(x=>x.id);r.objects=r.objects.filter(x=>x.assetId!==a.id);r.axis=r.axis.filter(x=>!removed.includes(x));for(const k of r.motion||[])for(const oid of removed)delete k.objects[oid];delete r.states[a.id];if(r.sceneId===a.id)r.sceneId='';}changed();renderAssets();}return;}
    if(d.clearAssetImage){const a=asset(d.clearAssetImage);if(a){a.image='';changed();renderAssets();}return;}
    if(d.removeState){delete record(true).states[d.removeState];changed();renderAssets();return;}
    if(d.deleteThread){if(confirm('删除此伏笔记录？')){doc.threads=doc.threads.filter(t=>t.id!==d.deleteThread);changed();renderReview();}return;}
    if(d.deleteAttempt){if(confirm('移除此生成记录及其费用？')){const r=record(true);r.attempts=r.attempts.filter(a=>a.id!==d.deleteAttempt);changed();renderCost();}return;}
    switch(d.act){
      case 'prev':case 'next':{const rows=flat(),i=rows.findIndex(x=>x.shot.id===shotId),j=i+(d.act==='prev'?-1:1);if(rows[j])pickShot(rows[j].shot.id);break;}
      case 'locate':{const cur=current();if(cur)(async()=>{await close();if(!dialog.open)await selectSegment(cur.ep.id,cur.seg.id,cur.shot.id);})();break;}
      case 'demo-stage':demoStage();break;
      case 'adopt-stage':if(confirm('采用示例作为实际调度前，请确认人物、道具名称及位置都符合当前镜头。')){record(true).sample=false;changed();renderStage();}break;
      case 'copy-stage':copyStage();break;
      case 'add-person':addObject('character');break;
      case 'add-prop':addObject('prop');break;
      case 'add-stage-asset':{const a=asset(panel.querySelector('#psStageAsset').value);if(a)addObject(a.kind,a.id);else setMessage('请选择人物或道具资产','warn');break;}
      case 'remove-object':{const r=record(true);r.objects=r.objects.filter(o=>o.id!==selected);r.axis=r.axis.filter(x=>x!==selected);for(const k of r.motion||[])delete k.objects[selected];selected='camera';changed();renderStage();break;}
      case 'new-asset':{const name=panel.querySelector('#psNewAssetName').value.trim();if(!name)return setMessage('请输入素材名称','warn');doc.assets.push({id:id(),kind:panel.querySelector('#psNewAssetKind').value,name,description:'',reference:'',image:''});changed();renderAssets();break;}
      case 'clear-firstFrame':case 'clear-lastFrame':record(true)[d.act.slice(6)]='';changed();renderAssets();break;
      case 'copy-last-frame':{const prev=prevRecord(),r=record(true);if(!prev?.lastFrame)return setMessage('上一镜没有末帧图片','warn');if(!r.firstFrame||confirm('用上一镜末帧替换本镜首帧？')){r.firstFrame=prev.lastFrame;changed();renderAssets();}break;}
      case 'add-state':{const aid=panel.querySelector('#psStateAsset').value;if(!aid)return setMessage('请先选择人物资产','warn');const r=record(true);r.states[aid]??={start:{},end:{}};changed();renderAssets();break;}
      case 'carry-states':{const prev=prevRecord();if(!prev||!Object.keys(prev.states).length)return setMessage('上一镜没有人物状态','warn');const r=record(true);if(Object.keys(r.states).length&&!confirm('用上一镜的结束状态覆盖本镜对应人物的开始状态？结束状态保留。'))return;for(const [aid,st] of Object.entries(prev.states)){r.states[aid]??={start:{},end:{}};r.states[aid].start=G.copy(st.end);}changed();renderAssets();break;}
      case 'apply-order':applyOrder();break;
      case 'discard-order':order=null;renderTimeline();break;
      case 'refresh-prompt':refreshPrompt();break;
      case 'copy-prompt':copyText(panel.querySelector('#psPrompt').value);break;
      case 'save-prompt':download(new Blob([panel.querySelector('#psPrompt').value],{type:'text/plain;charset=utf-8'}),`${current()?.seg.seg_code||'segment'}-prompt.txt`);break;
      case 'new-thread':doc.threads.push({id:id(),title:'',setup:current()?.label||'',payoff:'',status:'open',note:''});changed();renderReview();break;
      case 'new-attempt':{const now=new Date(),date=`${now.getFullYear()}-${String(now.getMonth()+1).padStart(2,'0')}-${String(now.getDate()).padStart(2,'0')}`;record(true).attempts.push({id:id(),date,cost:0,result:'pending',note:''});changed();renderCost();break;}
    }
  }
  document.getElementById('btnProductionWorkspace').addEventListener('click',open);
})();
