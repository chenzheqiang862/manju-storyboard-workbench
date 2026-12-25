/* Original planning math — shared by the browser and offline tests. */
(function(root,factory){const api=factory();if(typeof module==='object'&&module.exports)module.exports=api;else root.PrevisLogic=api;})(globalThis,()=>{
  'use strict';
  const NAMES=['骨盆','胸口','头','左肩','左肘','左手','右肩','右肘','右手','左髋','左膝','左脚','右髋','右膝','右脚'];
  const BONES=[[0,1],[1,2],[1,3],[3,4],[4,5],[1,6],[6,7],[7,8],[0,9],[9,10],[10,11],[0,12],[12,13],[13,14]];
  const CAM=['x','y','tx','ty','height','pitch','lens','yaw','roll'];
  const copy=x=>JSON.parse(JSON.stringify(x)),clamp=(n,a,b)=>Math.max(a,Math.min(b,n)),lerp=(a,b,t)=>a+(b-a)*t;
  const wrapAngle=a=>((a+180)%360+360)%360-180;
  const yawDegrees=c=>Number.isFinite(c.yaw)?c.yaw:Math.hypot(c.tx-c.x,c.ty-c.y)<.00001?-90:Math.atan2(c.ty-c.y,c.tx-c.x)*180/Math.PI;
  const angleLerp=(a,b,t)=>wrapAngle(a+wrapAngle(b-a)*t);
  const cameraKey=c=>Object.fromEntries(CAM.map(k=>[k,k==='yaw'?(Number.isFinite(c.yaw)?c.yaw:null):k==='roll'?(c.roll||0):c[k]]));
  const axisDragDelta=(dx,dy,sx,sy,meters)=>{const len=Math.hypot(sx,sy);return len<12?-dy*meters/80:(dx*sx+dy*sy)*meters/(len*len);};
  const STAND=[[0,.53,0],[0,.78,0],[0,.94,0],[-.13,.77,0],[-.19,.60,0],[-.20,.44,.02],[.13,.77,0],[.19,.60,0],[.20,.44,.02],[-.085,.52,0],[-.09,.28,0],[-.10,.055,.035],[.085,.52,0],[.09,.28,0],[.10,.055,.035]];
  function preset(name){const p=copy(STAND);switch(name){case 'reach':p[4]=[-.12,.78,.17];p[5]=[-.09,.78,.34];p[7]=[.12,.78,.17];p[8]=[.09,.78,.34];break;case 'walk':p[4][2]=.1;p[5][2]=.16;p[7][2]=-.1;p[8][2]=-.16;p[10][2]=-.10;p[11][2]=-.25;p[13][2]=.13;p[14][2]=.23;break;case 'sit':for(let i=0;i<15;i++)p[i][1]-=.26;p[10]=[-.09,.25,.24];p[13]=[.09,.25,.24];p[11]=[-.09,.055,.25];p[14]=[.09,.055,.25];p[5]=[-.11,.29,.22];p[8]=[.11,.29,.22];break;case 'kneel':for(let i=0;i<15;i++)p[i][1]-=.26;p[10]=[-.09,.055,.16];p[13]=[.09,.055,.16];p[11]=[-.09,.045,-.10];p[14]=[.09,.045,-.10];break;case 'lie':for(let i=0;i<15;i++)p[i]=[p[i][0],.09+p[i][2],p[i][1]-.5];break;case 'crouch':for(let i=0;i<15;i++)p[i][1]*=.68;p[10]=[-.1,.20,.18];p[13]=[.1,.20,.18];p[11]=[-.1,.055,.05];p[14]=[.1,.055,.05];break;}return p;}
  const pose=o=>Array.isArray(o?.pose)&&o.pose.length===15?copy(o.pose):preset('stand');
  function snapshot(s,time){return {time:clamp(Number(time)||0,0,1),camera:cameraKey(s.camera),objects:Object.fromEntries(s.objects.map(o=>[o.id,{x:o.x,y:o.y,angle:o.angle,elevation:o.elevation||0,...(o.kind==='character'?{pose:pose(o)}:{})}]))};}
  function keys(s){return [...(s.motion||[])].sort((a,b)=>a.time-b.time);}
  function putKey(s,t){const k=snapshot(s,t);s.motion=keys(s).filter(x=>Math.abs(x.time-k.time)>.00001);s.motion.push(k);s.motion.sort((a,b)=>a.time-b.time);return k;}
  function segment(ks,t){if(!ks.length)return null;if(t<=ks[0].time)return [ks[0],ks[0],0];if(t>=ks.at(-1).time)return [ks.at(-1),ks.at(-1),0];let a=ks[0],b=ks[1];for(let i=1;i<ks.length;i++){if(ks[i].time>=t){a=ks[i-1];b=ks[i];break;}}return [a,b,(t-a.time)/(b.time-a.time)];}
  // Camera splines use time-aware cubic Hermite interpolation, not actor pose interpolation.
  function curveValue(ks,a,b,k,u){
    if(a===b)return a.camera[k];
    const i=ks.indexOf(a),j=i+1,prev=ks[Math.max(0,i-1)],next=ks[Math.min(ks.length-1,j+1)],dt=b.time-a.time;
    const va=a.camera[k],vb=b.camera[k],m0=(b.camera[k]-prev.camera[k])/(b.time-prev.time)*dt,m1=(next.camera[k]-a.camera[k])/(next.time-a.time)*dt;
    return (2*u*u*u-3*u*u+1)*va+(u*u*u-2*u*u+u)*m0+(-2*u*u*u+3*u*u)*vb+(u*u*u-u*u)*m1;
  }
  function applyTracking(s,q,ks){
    const target=q.objects.find(o=>o.id===s.motionTarget&&o.kind==='character'),mode=s.motionFollow||'none';
    if(!target||mode==='none'||!ks.length)return q;
    const c=q.camera,anchor=ks[0],base=anchor.objects[target.id]||s.objects.find(o=>o.id===target.id);
    if(mode==='follow'&&base){
      c.x=clamp(target.x+anchor.camera.x-base.x,0,s.room.width);
      c.y=clamp(target.y+anchor.camera.y-base.y,0,s.room.depth);
    }
    c.tx=target.x;c.ty=target.y;c.yaw=null;
    const aimY=(target.elevation||0)+target.height*(pose(target)[1][1]||.65);
    c.pitch=clamp(Math.atan2(c.height-aimY,Math.max(.001,Math.hypot(c.x-c.tx,c.y-c.ty)))*180/Math.PI,-75,75);
    return q;
  }
  function sample(s,t){const q={...s,camera:{...s.camera},objects:s.objects.map(o=>({...o,...(o.pose?{pose:copy(o.pose)}:{})}))},ks=keys(s),seg=segment(ks,clamp(t,0,1));if(!seg)return q;const [a,b,u]=seg,e=s.motionEase==='smooth'?u*u*(3-2*u):u;for(const k of CAM.filter(k=>k!=='yaw'&&k!=='roll'))q.camera[k]=s.motionPath==='curve'&&['x','y','tx','ty','height'].includes(k)?curveValue(ks,a,b,k,e):lerp(a.camera[k],b.camera[k],e);q.camera.roll=angleLerp(a.camera.roll||0,b.camera.roll||0,e);q.camera.yaw=e===0?(a.camera.yaw??null):e===1?(b.camera.yaw??null):!Number.isFinite(a.camera.yaw)&&!Number.isFinite(b.camera.yaw)?null:angleLerp(yawDegrees(a.camera),yawDegrees(b.camera),e);q.camera.height=clamp(q.camera.height,.1,20);for(const k of ['x','tx'])q.camera[k]=clamp(q.camera[k],0,s.room.width);for(const k of ['y','ty'])q.camera[k]=clamp(q.camera[k],0,s.room.depth);for(const o of q.objects){const x=a.objects[o.id],y=b.objects[o.id];if(!x&&!y)continue;const f=x||y,g=y||x;o.x=clamp(lerp(f.x,g.x,e),0,s.room.width);o.y=clamp(lerp(f.y,g.y,e),0,s.room.depth);o.elevation=clamp(lerp(f.elevation??o.elevation??0,g.elevation??o.elevation??0,e),0,12);const delta=((g.angle-f.angle+540)%360)-180;o.angle=((f.angle+delta*e)%360+360)%360;if(o.kind==='character'){const p=f.pose||pose(o),r=g.pose||pose(o);o.pose=p.map((v,i)=>v.map((c,j)=>lerp(c,r[i][j],e)));}}return applyTracking(s,q,ks);}
  function applySample(s,t){const p=sample(s,t);s.camera=p.camera;s.objects=p.objects;return s;}

  const MOVES={push:'推进',pull:'拉远',slideLeft:'左横移',slideRight:'右横移',panLeft:'向左摇镜',panRight:'向右摇镜',orbitLeft:'逆时针环绕',orbitRight:'顺时针环绕',rise:'升镜',lower:'降镜',zoomIn:'变焦拉近',zoomOut:'变焦拉远',follow:'人物跟拍'};
  function makeMove(s,move,targetId,amount=1){
    if(!MOVES[move])throw Error('未知运镜预设');
    amount=clamp(Number(amount)||1,.25,2);
    const source={...s,motionFollow:'none'},old=keys(source),start=sample(source,0),c0=start.camera;
    const actor=start.objects.find(o=>o.id===targetId&&o.kind==='character');
    if(move==='follow'&&!actor)throw Error('跟拍需要选择场景中的人物');
    const tx=actor?.x??c0.tx,ty=actor?.y??c0.ty,dx=c0.x-tx,dy=c0.y-ty,dist=Math.hypot(dx,dy);
    const ux=dist>.001?dx/dist:0,uy=dist>.001?dy/dist:1,orbit=move.startsWith('orbit');
    // Keep every existing actor/pose key. When possible add intermediate orbit points for smooth curvature.
    const times=[...new Set([0,...old.map(k=>k.time),1])].sort((a,b)=>a-b);
    if(times.length>24)throw Error('关键帧已达上限，请先保留起止帧或删除少量关键帧');
    if(orbit)for(const t of [.25,.5,.75])if(times.length<24&&!times.some(x=>Math.abs(t-x)<.00001))times.push(t);
    times.sort((a,b)=>a-b);
    const travel=Math.max(.25,dist*.45)*amount;
    const motion=times.map(t=>{
      const state=sample(source,t),frame=snapshot(state,t),c=frame.camera={...c0};let a;
      if(move==='push'||move==='pull'){a=move==='push'?-Math.min(dist*.8,travel):travel;c.x+=ux*a*t;c.y+=uy*a*t;}
      else if(move.startsWith('slide')){a=(move==='slideLeft'?1:-1)*travel*t;c.x-=uy*a;c.y+=ux*a;}
      else if(move.startsWith('orbit')){a=(move==='orbitLeft'?-1:1)*Math.PI/2*amount*t;c.x=tx+Math.cos(a)*dx-Math.sin(a)*dy;c.y=ty+Math.sin(a)*dx+Math.cos(a)*dy;}
      else if(move.startsWith('pan')){a=(move==='panLeft'?-1:1)*Math.PI/6*amount*t;const vx=tx-c0.x,vy=ty-c0.y;c.tx=c.x+Math.cos(a)*vx-Math.sin(a)*vy;c.ty=c.y+Math.sin(a)*vx+Math.cos(a)*vy;c.yaw=wrapAngle(yawDegrees(c0)+a*180/Math.PI);}
      else if(move==='rise'||move==='lower')c.height+= (move==='rise'?1:-1)*1.5*amount*t;
      else if(move.startsWith('zoom'))c.lens*=1+(move==='zoomIn'?1:-.45)*amount*t;
      c.x=clamp(c.x,0,s.room.width);c.y=clamp(c.y,0,s.room.depth);c.tx=clamp(c.tx,0,s.room.width);c.ty=clamp(c.ty,0,s.room.depth);c.height=clamp(c.height,.1,20);c.lens=clamp(c.lens,10,200);
      if(!move.startsWith('pan')&&actor){c.tx=actor.x;c.ty=actor.y;c.yaw=null;}
      else if(orbit){c.tx=tx;c.ty=ty;c.yaw=null;}
      frame.camera=cameraKey(c);return frame;
    });
    return {motion,motionPath:orbit?'curve':'linear',motionFollow:move==='follow'?'follow':actor&&!move.startsWith('pan')?'look':'none',motionTarget:actor?.id||''};
  }
  function describeMotion(s,duration){
    const ks=keys(s);if(!ks.length)return [];
    const target=s.objects.find(o=>o.id===s.motionTarget&&o.kind==='character'),tracking=target&&['look','follow'].includes(s.motionFollow);
    const times=[...new Set([0,...ks.map(k=>k.time),1])].sort((a,b)=>a-b),fmt=n=>Number(n.toFixed(2));
    const yaw=yawDegrees;
    const distance=c=>Math.hypot(c.tx-c.x,c.ty-c.y);
    const result=[];
    for(let i=1;i<times.length;i++){
      const t0=times[i-1],t1=times[i],a=sample(s,t0).camera,b=sample(s,t1).camera,move=Math.hypot(b.x-a.x,b.y-a.y),turn=((yaw(b)-yaw(a)+540)%360)-180,dist=distance(b)-distance(a),labels=[];
      if(tracking&&s.motionFollow==='follow')labels.push('跟拍'+(target.name||'目标人物')+'，保持初始相对机位（场地边界内）');
      else if(move>.04){if(Math.abs(turn)>5&&Math.abs(dist)<move*.5)labels.push('绕主体方向移动');else{if(dist<-.08)labels.push('向主体推进');else if(dist>.08)labels.push('远离主体拉远');const ang=yaw(a)*Math.PI/180,lateral=-(b.x-a.x)*Math.sin(ang)+(b.y-a.y)*Math.cos(ang);if(Math.abs(lateral)>.1)labels.push('横移'+(lateral>0?'（画面右侧）':'（画面左侧）'));if(!labels.length)labels.push('移动机位');}}
      if(move<=.04&&Math.abs(turn)>3)labels.push('水平摇镜');
      if(Math.abs(b.height-a.height)>.04)labels.push(b.height>a.height?'升高机位':'降低机位');
      if(Math.abs(b.pitch-a.pitch)>2)labels.push(b.pitch>a.pitch?'向下俯摇':'向上仰摇');
      if(Math.abs(wrapAngle((b.roll||0)-(a.roll||0)))>2)labels.push('摄影机横滚（倾斜画面）');
      if(Math.abs(b.lens-a.lens)>1)labels.push(b.lens>a.lens?'变焦拉近':'变焦拉远');
      if(tracking&&s.motionFollow==='look')labels.push('持续注视'+(target.name||'目标人物'));
      if(!labels.length)labels.push('固定机位');
      result.push(`${fmt(t0*duration)}—${fmt(t1*duration)}秒：${labels.join('，')}；${s.motionPath==='curve'?'沿平滑曲线，':''}${s.motionEase==='smooth'?'缓入缓出，':''}机高 ${fmt(a.height)}→${fmt(b.height)}m，焦距 ${fmt(a.lens)}→${fmt(b.lens)}mm。`);
    }
    return result;
  }
  function poseFromMediaPipe(data){let p=data?.worldLandmarks??data?.poseWorldLandmarks??data?.landmarks??data?.poseLandmarks??data;if(Array.isArray(p)&&Array.isArray(p[0]))p=p[0];if(!Array.isArray(p)||p.length!==33||p.some(v=>!v||!['x','y','z'].every(k=>Number.isFinite(v[k]))))throw Error('需要包含33个三维坐标的 MediaPipe 姿态 JSON');const mean=(i,j)=>Object.fromEntries(['x','y','z'].map(k=>[k,(p[i][k]+p[j][k])/2]));const hip=mean(23,24),shoulder=mean(11,12),feet=Math.max(p[27].y,p[28].y,p[31].y,p[32].y),head=p[0],height=Math.max(.01,feet-head.y)*1.07;const scale=1/height;const map=v=>[clamp((v.x-hip.x)*scale,-1.5,1.5),clamp((feet-v.y)*scale+.04,-.2,1.8),clamp((hip.z-v.z)*scale,-1.5,1.5)];return [hip,shoulder,head,p[11],p[13],p[15],p[12],p[14],p[16],p[23],p[25],p[27],p[24],p[26],p[28]].map(map);}
  function otio(shots,doc,rate=24){if(![24,25,30,60].includes(rate))throw Error('无效帧率');const stamp=value=>({'OTIO_SCHEMA':'RationalTime.1',rate,value});const range=n=>({'OTIO_SCHEMA':'TimeRange.1',start_time:stamp(0),duration:stamp(n)});const common=(name)=>({name,metadata:{},effects:[],markers:[],source_range:null,enabled:true});let cumulative=0,frames=0;const children=shots.map((s,i)=>{const r=doc.shots[s.id],duration=globalThis.ProductionGeometry?.plannedDuration(s,r)||r?.duration||Number(s.duration_sec)||1;cumulative+=duration*rate;const n=Math.max(1,Math.round(cumulative)-frames);frames+=n;return {'OTIO_SCHEMA':'Clip.1',...common(`镜头 ${s.shot_code||i+1}`),metadata:{shot_id:s.id,description:s.subject_action||'',dialogue:s.dialogue_text||'',planned:true},source_range:range(n),media_reference:{'OTIO_SCHEMA':'MissingReference.1',name:'尚未绑定成片',metadata:{},available_range:range(n),available_image_bounds:null}};});return {'OTIO_SCHEMA':'Timeline.1',name:'Manju 分镜规划',metadata:{planning_only:true},global_start_time:stamp(0),tracks:{'OTIO_SCHEMA':'Stack.1',...common('tracks'),children:[{'OTIO_SCHEMA':'Track.1',...common('分镜'),kind:'Video',children}]}};}
  return {NAMES,BONES,CAM,wrapAngle,yawDegrees,angleLerp,axisDragDelta,preset,pose,snapshot,keys,putKey,sample,applySample,MOVES,makeMove,describeMotion,poseFromMediaPipe,otio};
});
