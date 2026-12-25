/* Pure director-tool calculations. No network or generated imagery. */
(function (root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  else root.ProductionGeometry = api;
})(typeof globalThis === 'undefined' ? this : globalThis, function () {
  'use strict';
  const rad = d => d * Math.PI / 180;
  const deg = r => r * 180 / Math.PI;
  const clamp = (n, a, b) => Math.min(b, Math.max(a, n));
  const ASPECTS = { '16:9': 16/9, '9:16': 9/16, '2.39:1': 2.39, '4:3': 4/3, '1:1': 1 };
  const STATE_FIELDS = { wardrobe: '服装', injury: '伤势', props: '持有道具', emotion: '情绪', stance: '姿态' };
  const copy = x => JSON.parse(JSON.stringify(x));
  function newShot() {
    return { room: { width: 12, depth: 8 }, camera: { x: 3, y: 6, tx: 6, ty: 3, height: 1.6, pitch: 0, yaw: null, roll: 0, lens: 35, aspect: '16:9' },
      objects: [], axis: [], sample: false, staged: false, refs: [], states: {}, sceneId: '', transition: 'unknown', duration: null, firstFrame:'', lastFrame:'',
      frameNote: '', note: '', status: 'planned', acceptance: '', attempts: [], motion: [], motionEase:'linear', motionPath:'linear', motionFollow:'none', motionTarget:'', light:'studio' };
  }
  function basis(c) {
    const dx = c.tx-c.x, dy = c.ty-c.y, free=Number.isFinite(c.yaw), coincident = !free && Math.hypot(dx,dy)<.00001;
    const yaw = free ? rad(c.yaw) : coincident ? -Math.PI/2 : Math.atan2(dy,dx), pitch = rad(c.pitch), roll=rad(c.roll||0);
    const right=[-Math.sin(yaw),Math.cos(yaw),0],up=[Math.cos(yaw)*Math.sin(pitch),Math.sin(yaw)*Math.sin(pitch),Math.cos(pitch)];
    return { yaw, coincident, forward: [Math.cos(yaw)*Math.cos(pitch),Math.sin(yaw)*Math.cos(pitch),-Math.sin(pitch)],
      right:right.map((n,i)=>n*Math.cos(roll)+up[i]*Math.sin(roll)),up:up.map((n,i)=>n*Math.cos(roll)-right[i]*Math.sin(roll)),
      hfov: 2*Math.atan(18/c.lens), aspect: ASPECTS[c.aspect] || 16/9 };
  }
  const dot = (a,b) => a.reduce((sum,v,i)=>sum+v*b[i],0);
  function cameraSpace(point,c,b=basis(c)) {
    const d = [point[0]-c.x,point[1]-c.y,point[2]-c.height];
    return [dot(d,b.right),dot(d,b.up),dot(d,b.forward)];
  }
  function project(point,c,w,h,b=basis(c)) {
    const [x,y,z] = cameraSpace(point,c,b);
    if (z < .08) return null;
    const focal = w/2/Math.tan(b.hfov/2);
    return { x: w/2 + focal*x/z, y: h/2 - focal*y/z, z, scale:focal/z };
  }
  function projectLine(p,q,c,w,h,b=basis(c)) {
    const da = cameraSpace(p,c,b)[2], db = cameraSpace(q,c,b)[2];
    if (da < .08 && db < .08) return null;
    if (da<.08 || db<.08) {
      const t = (.080001-da)/(db-da), near = p.map((v,i)=>v+(q[i]-v)*t);
      if (da<.08) p=near; else q=near;
    }
    const a=project(p,c,w,h,b), z=project(q,c,w,h,b);
    return a && z ? [a,z] : null;
  }
  function cone(c, length) {
    const b=basis(c), a=b.hfov/2;
    return [[c.x,c.y],...[-a,a].map(v=>[c.x+length*Math.cos(b.yaw+v),c.y+length*Math.sin(b.yaw+v)])];
  }
  function facing(camera, object) {
    const dx=camera.x-object.x,dy=camera.y-object.y,l=Math.hypot(dx,dy),a=rad(object.angle);
    if(l<.01)return '机位与人物重合';
    const value=(dx*Math.cos(a)+dy*Math.sin(a))/l;
    return value>.5?'正面':value<-.5?'背面':'侧面';
  }
  function axisInfo(s) {
    const [a,b] = (s.axis || []).map(id=>s.objects.find(o=>o.id===id));
    if (!a || !b || Math.hypot(a.x-b.x,a.y-b.y)<.01) return null;
    const distance=((b.x-a.x)*(s.camera.y-a.y)-(b.y-a.y)*(s.camera.x-a.x))/Math.hypot(b.x-a.x,b.y-a.y);
    return { a,b,distance,side:Math.abs(distance)<.1?0:Math.sign(distance) };
  }
  function axisReview(current,prev) {
    if(current.sample || prev?.sample)return {level:'muted',text:'示例调度不参与正式跨镜越轴审查。'};
    const now=axisInfo(current), old=prev && axisInfo(prev);
    if (!now) return {level:'muted',text:'选择两名人物建立对话轴线。'};
    if (!now.side) return {level:'warn',text:'摄影机几乎位于轴线上，检查正反打方向。'};
    if (!old || !old.side || !current.sceneId || current.sceneId!==prev.sceneId || current.transition!=='continuous') return {level:'muted',text:'当前轴线已建立；需同一场景、连续衔接与上一镜轴线才能比较。'};
    if (!now.a.assetId || !now.b.assetId || !old.a.assetId || !old.b.assetId) return {level:'muted',text:'将两名人物绑定到同一组演员资产后可检查跨镜越轴。'};
    const same=now.a.assetId===old.a.assetId && now.b.assetId===old.b.assetId;
    const reversed=now.a.assetId===old.b.assetId && now.b.assetId===old.a.assetId;
    if (!same && !reversed) return {level:'muted',text:'前后镜使用不同轴线人物，无法直接比较。'};
    const oa=same?old.a:old.b, ob=same?old.b:old.a;
    if (current.room.width!==prev.room.width || current.room.depth!==prev.room.depth || Math.hypot(now.a.x-oa.x,now.a.y-oa.y)>.2 || Math.hypot(now.b.x-ob.x,now.b.y-ob.y)>.2)
      return {level:'warn',text:'两镜人物位置或场地坐标已变化，需人工确认新轴线。'};
    return now.side===(same?old.side:-old.side) ? {level:'ok',text:'同一人物轴线两镜位于同一侧。'} : {level:'warn',text:'可能越轴：两镜摄影机位于同一对话轴线的不同侧。'};
  }
  function continuityReview(flat,doc) {
    const names=Object.fromEntries(doc.assets.map(a=>[a.id,a.name||a.id])), reports=[];
    for(let i=1;i<flat.length;i++) {
      const a=flat[i-1], b=flat[i], prev=doc.shots[a.shot.id], cur=doc.shots[b.shot.id];
      if(!cur || cur.transition==='reset') continue;
      const label=`${a.label} → ${b.label}`;
      if(cur.transition!=='continuous') {
        if(prev && (Object.keys(prev.states||{}).length || prev.lastFrame) && (Object.keys(cur.states||{}).length || cur.firstFrame)) reports.push({level:'muted',label,shotId:b.shot.id,text:'未标明是否同一连续时空；请确认衔接。'});
        continue;
      }
      if (!prev) {reports.push({level:'muted',label,shotId:b.shot.id,text:'上一镜未记录制作状态，无法核对。'});continue;}
      if(prev.sceneId && cur.sceneId && prev.sceneId!==cur.sceneId) reports.push({level:'warn',label,shotId:b.shot.id,text:'标记为连续衔接，但场景资产不同。'});
      const axis=axisReview(cur,prev); if(axis.level==='warn') reports.push({...axis,label,shotId:b.shot.id});
      if(prev.lastFrame && !cur.firstFrame) reports.push({level:'muted',label,shotId:b.shot.id,text:'上一镜已保存末帧；下一镜尚未记录首帧。'});
      for(const [aid,st] of Object.entries(cur.states||{})) {
        const previous=prev.states?.[aid];
        if(!previous) {reports.push({level:'muted',label,shotId:b.shot.id,text:`${names[aid]||aid}：上一镜没有对应状态记录。`});continue;}
        for(const [key,name] of Object.entries(STATE_FIELDS)) {
          const x=String(previous.end?.[key]||'').trim(), y=String(st.start?.[key]||'').trim();
          if(x && y && x!==y) reports.push({level:'warn',label,shotId:b.shot.id,text:`${names[aid]||aid} · ${name}：上一镜结束「${x}」→ 本镜开始「${y}」，请核对变化是否合理。`});
          else if(Boolean(x)!==Boolean(y)) reports.push({level:'muted',label,shotId:b.shot.id,text:`${names[aid]||aid} · ${name}：衔接一侧缺少记录。`});
        }
      }
    }
    return reports;
  }
  function plannedDuration(shot,record) {
    const n=record?.duration ?? shot.estimated_duration_sec;
    return Number.isFinite(Number(n)) && Number(n)>0 ? Number(n) : 0;
  }
  function promptForShots(shots,doc,mode='seedance') {
    const lines=[mode==='seedance'?'视频生成提示词（Seedance 手动粘贴版）':'视频生成提示词（通用版）', '按给定镜头顺序、原文对白与参考素材生成。未写明的信息不自行补编；人物、服装、道具、光线和位置保持一致。'];
    const refs=[...new Set(shots.flatMap(sh=>{const r=doc.shots[sh.id];return [...(r?.refs||[]),...(!r?.sample?(r?.objects||[]).map(o=>o.assetId).filter(Boolean):[]),...(r?.sceneId?[r.sceneId]:[])];}))];
    const assets=refs.map(id=>doc.assets.find(a=>a.id===id)).filter(Boolean);
    const refNumbers=Object.fromEntries(assets.map((a,i)=>[a.id,i+1]));
    if(assets.length) {lines.push('参考素材（在视频工具中手动按序上传，以实际上传顺序为准）：');assets.forEach((a,i)=>lines.push(`参考 ${i+1}：${a.name}${a.reference?' · '+a.reference:''}${a.description?' · '+a.description:''}`));}
    let t=0;
    const fmt=n=>Number(n.toFixed(2)).toString();
    const prior = doc.shots;
    for(const sh of shots) {
      const r=prior[sh.id],d=plannedDuration(sh,r);
      lines.push('',`${fmt(t)}—${fmt(t+d)} 秒｜镜头 ${sh.shot_code||''}${sh.locked?'（原分镜锁定）':''}`); t+=d;
      for(const [key,label] of [['subject_action','画面与动作'],['shot_size','景别'],['camera_position','机位'],['angle','角度'],['camera_move','运镜'],['lighting','光线'],['focus_depth','焦深'],['sound_type','声音'],['audio_bridge','声画衔接'],['cut_in','切入'],['cut_out','切出'],['reference_usage','原分镜参考素材']]) if(sh[key]) lines.push(`${label}：${sh[key]}`);
      // Keep the existing words verbatim, even when a line has multiple speakers.
      const items=(sh.dialogue_items||[]).filter(x=>x.text || x.dialogue_text);
      if(items.length) items.forEach(item=>lines.push(`对白（原文）：${item.speaker||item.dialogue_speaker||sh.dialogue_speaker||''}「${item.text||item.dialogue_text}」`));
      else if(sh.dialogue_text) lines.push(`对白（原文）：${sh.dialogue_speaker||''}「${sh.dialogue_text}」`);
      if(r) {
        if((r.staged || r.objects.length) && !r.sample) {
          const c=r.camera, b=basis(c);
          lines.push(`调度参考（需人工核对与原分镜是否一致）：${c.aspect}，${c.lens}mm 等效焦距，机高 ${fmt(c.height)}m，${c.pitch>0?'俯':c.pitch<0?'仰':'平'}拍 ${Math.abs(c.pitch)}°，位置 (${fmt(c.x)},${fmt(c.y)})，偏航 ${fmt(deg(b.yaw))}°，横滚 ${fmt(c.roll||0)}°，水平视角 ${fmt(deg(b.hfov))}°。`);
          r.objects.forEach(o=>lines.push(`站位：${o.name||doc.assets.find(a=>a.id===o.assetId)?.name||'未命名'} (${fmt(o.x)},${fmt(o.y)})，离地 ${fmt(o.elevation||0)}m，朝向 ${fmt(o.angle)}°${refNumbers[o.assetId]?'，参考 '+refNumbers[o.assetId]:''}。`));
          if(r.motion?.length){const moves=globalThis.PrevisLogic?.describeMotion(r,d)||[];if(moves.length)lines.push('运镜时间段（根据实际预演轨迹推导，需核对原分镜）：',...moves);lines.push(`动态预演关键帧（${r.motionEase==='smooth'?'缓入缓出':'线性'}；预览并非真实成片，核对锁定的原运镜）：`);for(const k of r.motion){const c=globalThis.PrevisLogic?.sample(r,k.time).camera||k.camera;lines.push(`${fmt(k.time*d)}秒：机位 (${fmt(c.x)},${fmt(c.y)})，偏航 ${fmt(deg(basis(c).yaw))}°，横滚 ${fmt(c.roll||0)}°，机高 ${fmt(c.height)}m，俯仰 ${fmt(c.pitch)}°，${fmt(c.lens)}mm；${Object.entries(k.objects||{}).filter(([id])=>r.objects.some(o=>o.id===id)).map(([id,o])=>`${r.objects.find(x=>x.id===id)?.name||'人物/道具'} (${fmt(o.x)},${fmt(o.y)}) 离地 ${fmt(o.elevation||0)}m 朝向 ${fmt(o.angle)}°`).join('；')}`);}}
        }
        for(const [aid,st] of Object.entries(r.states)) for(const phase of ['start','end']) {const info=Object.entries(st[phase]||{}).filter(([,v])=>v).map(([k,v])=>`${STATE_FIELDS[k]||k}：${v}`).join('；');if(info)lines.push(`${doc.assets.find(a=>a.id===aid)?.name||aid} ${phase==='start'?'起始':'结束'}：${info}`);}
        const localRefs=[...new Set([...r.refs,...(!r.sample?r.objects.map(o=>o.assetId).filter(Boolean):[]),r.sceneId].filter(Boolean))].map(id=>refNumbers[id]).filter(Boolean);
        if(localRefs.length)lines.push(`本镜对应参考：${localRefs.join('、')}`);
        if(r.firstFrame || r.lastFrame)lines.push(`已记录${r.firstFrame?'首帧':''}${r.firstFrame&&r.lastFrame?'、':''}${r.lastFrame?'末帧':''}图片，请在视频工具中手动关联。`);
        if(r.frameNote)lines.push(`首尾帧衔接：${r.frameNote}`);
        if(r.note)lines.push(`导演补充：${r.note}`);
      }
    }
    lines.push('',`计划总时长：${fmt(t)} 秒。时长是规划值；生成前检查对白、动作与目标模型限制。`);
    return lines.join('\n');
  }
  function productionSummary(flat,doc) {
    let cost=0, attempts=0, acceptedAttempts=0, rejected=0, done=0, archivedRecords=0, archivedCost=0;
    const live=new Set(flat.map(x=>x.shot.id));
    for(const {shot} of flat) {
      const r=doc.shots[shot.id]; if(!r)continue;
      if(r.status==='accepted')done++;
    }
    for(const [sid,r] of Object.entries(doc.shots)){
      if(!live.has(sid))archivedRecords++;
      for(const a of r.attempts||[]) {cost+=a.cost;attempts++;if(!live.has(sid))archivedCost+=a.cost;if(a.result==='accepted')acceptedAttempts++;if(a.result==='rejected')rejected++;}
    }
    return {totalShots:flat.length,done,attempts,acceptedAttempts,rejected,cost:Number(cost.toFixed(4)),archivedRecords,archivedCost:Number(archivedCost.toFixed(4)),rejectRate:acceptedAttempts+rejected?rejected/(acceptedAttempts+rejected):null};
  }
  return {ASPECTS,STATE_FIELDS,rad,deg,clamp,copy,newShot,basis,cameraSpace,project,projectLine,cone,facing,axisInfo,axisReview,continuityReview,plannedDuration,promptForShots,productionSummary};
});
