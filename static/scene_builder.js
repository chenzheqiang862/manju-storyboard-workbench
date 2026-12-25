/* Original, offline scene layout and coverage suggestions. */
(function(root,factory){const api=factory();if(typeof module==='object'&&module.exports)module.exports=api;else root.SceneBuilder=api;})(globalThis,()=>{
  'use strict';
  const clamp=(n,a,b)=>Math.max(a,Math.min(b,n));
  const COLORS={wood:0x784a29,stone:0x9da3a8,cream:0xd1c2a3,dark:0x3d4c59,red:0xb33d2b,glass:0x85b8cc,gold:0xcca64a,green:0x65965c};
  const nativeShape=s=>['box','wall','table','chair','pillar','sphere'].includes(s)?s:'box';
  // Conservative ground-plane oriented box intersection, including height.
  // This is a planning approximation (window holes, mesh detail and poses
  // are not evaluated). Ignore the subject itself, not other blockers.
  function blocked(camera,target,object){
    const a=(Math.PI/2-(object.angle||0)*Math.PI/180);
    const transform=(x,y)=>{const dx=x-object.x,dy=y-object.y;return [dx*Math.cos(a)-dy*Math.sin(a),dx*Math.sin(a)+dy*Math.cos(a)];};
    const p=transform(camera.x,camera.y),q=transform(target.x,target.y);
    p.push(camera.height);q.push(target.height);
    const base=object.elevation||0,lo=[-object.width/2,-object.depth/2,base],hi=[object.width/2,object.depth/2,base+object.height];
    let t0=0,t1=.98;
    for(let i=0;i<3;i++){const v=q[i]-p[i];if(Math.abs(v)<1e-8){if(p[i]<lo[i]||p[i]>hi[i])return false;continue;}
      const l=(lo[i]-p[i])/v,h=(hi[i]-p[i])/v;t0=Math.max(t0,Math.min(l,h));t1=Math.min(t1,Math.max(l,h));if(t0>t1)return false;}
    return t1>=.02&&t0<.98;
  }
  function coverage(stage,geometry,selected){
    const actors=stage.objects.filter(o=>o.kind==='character'),fallback={id:'',x:stage.room.width/2,y:stage.room.depth/2,height:1.7,width:.5};
    const primary=actors.find(o=>o.id===selected)||actors.find(o=>o.id===stage.axis?.[0])||actors[0]||fallback;
    const secondary=actors.find(o=>o.id!==primary.id&&stage.axis?.includes(o.id))||actors.find(o=>o.id!==primary.id);
    const center=secondary?{x:(primary.x+secondary.x)/2,y:(primary.y+secondary.y)/2,height:Math.max(primary.height,secondary.height)}:primary;
    const side=(x,y)=>secondary?Math.sign((secondary.x-primary.x)*(y-primary.y)-(secondary.y-primary.y)*(x-primary.x)):0;
    const preferred=side(stage.camera.x,stage.camera.y)||1;
    const specs=[
      {id:'wide',name:'全景 / 建立空间',subject:center,subjects:secondary?[primary,secondary]:[primary],lens:24,dist:Math.max(4,(secondary?Math.hypot(primary.x-secondary.x,primary.y-secondary.y):0)*1.5),height:1.8,aim:.55},
      {id:'medium',name:'中景 / 主人物',subject:primary,subjects:[primary],lens:50,dist:3.3,height:1.45,aim:.72},
      {id:'close',name:'近景 / 情绪',subject:primary,subjects:[primary],lens:75,dist:2.2,height:primary.height*.86,aim:.88},
      ...(secondary?[{id:'reverse',name:'反打 / 对手人物',subject:secondary,subjects:[secondary],lens:50,dist:3.3,height:1.45,aim:.72},
        {id:'over',name:'过肩 / 对话关系',subject:primary,subjects:[primary],lens:45,dist:Math.max(2.5,Math.hypot(primary.x-secondary.x,primary.y-secondary.y)+.8),height:secondary.height*.91,aim:.72,over:secondary}]:[]),
      {id:'high',name:'高机位 / 调度关系',subject:center,subjects:secondary?[primary,secondary]:[primary],lens:32,dist:3.8,height:3.2,aim:.3}
    ];
    const directions=Array.from({length:24},(_,i)=>i*Math.PI/12);
    const candidates=[];
    for(const s of specs){
      const variants=[];
      for(const angle of directions){
        for(const scale of [1,.75,1.25]){
          const x=s.subject.x+Math.cos(angle)*s.dist*scale,y=s.subject.y+Math.sin(angle)*s.dist*scale;
          if(x<.12||y<.12||x>stage.room.width-.12||y>stage.room.depth-.12)continue;
          if(secondary&&side(x,y)&&side(x,y)!==preferred)continue;
          const len=Math.hypot(x-s.subject.x,y-s.subject.y);
          if(len<.12)continue;
          const pitch=Math.atan2(s.height-s.subject.height*s.aim,len)*180/Math.PI;
          const c={...stage.camera,x,y,tx:s.subject.x,ty:s.subject.y,lens:s.lens,height:clamp(s.height,.1,20),pitch:clamp(pitch,-75,75)};
          const bh=960/(geometry.ASPECTS[c.aspect]||16/9),notIn=[],obstructions=[];
          let headroom=0;
          for(const person of s.subjects){
            const aim={x:person.x,y:person.y,height:person.height*s.aim};
            const p=geometry.project([aim.x,aim.y,aim.height],c,960,bh);
            if(!p||p.x<40||p.x>920||p.y<30||p.y>bh-30)notIn.push(person.id||'中心');
            const head=geometry.project([person.x,person.y,person.height*1.015],c,960,bh);
            if(!head||head.y<bh*.07||head.y>bh*.68){headroom+=30;if(!head||head.y<0||head.y>bh)notIn.push(person.id||'头部');}
            if(s.id==='wide'||s.id==='high'){const feet=geometry.project([person.x,person.y,0],c,960,bh);if(!feet||feet.y>bh*.95||feet.y<0)headroom+=15;}
            for(const o of stage.objects)if(o.id!==person.id&&!(s.over&&o.id===s.over.id)&&blocked(c,aim,o))obstructions.push(o.name||o.id);
          }
          // For over-shoulder prefer the other actor in the foreground, but tell
          // the director if no plausible shoulder position was found.
          let shoulder=0;
          if(s.over){const p=geometry.project([s.over.x,s.over.y,s.over.height*.78],c,960,bh);shoulder=p&&p.x>-180&&p.x<1140&&p.z<len?0:12;}
          const score=notIn.length*100+obstructions.length*50+headroom+shoulder*3+Math.abs(scale-1)*5+Math.hypot(c.x-stage.camera.x,c.y-stage.camera.y)*.05;
          variants.push({camera:c,score,obstructions:[...new Set(obstructions)],notIn,shoulder,headroom});
        }
      }
      variants.sort((a,b)=>a.score-b.score);
      if(variants.length){const best=variants[0];candidates.push({id:s.id,name:s.name,...best,warning:[best.notIn.length?'主体或头部可能出框':'',best.headroom?'头顶/全身余量需确认':'',best.obstructions.length?'可能遮挡：'+best.obstructions.join('、'):'',best.shoulder?'过肩前景需手工确认':'',!actors.length?'尚无演员，以场地中心估算':''].filter(Boolean).join('；')||'未发现明显几何遮挡，仍需人工确认'});}
    }
    return candidates;
  }
  function fittedSize(dimensions){const q=[...dimensions];if(q.some(n=>!Number.isFinite(n)||n<=0))return null;const factor=Math.min(1,20/Math.max(...q));return {width:clamp(q[0]*factor,.05,20),height:clamp(q[1]*factor,.05,20),depth:clamp(q[2]*factor,.05,20),adjusted:factor!==1||Math.min(...q)*factor<.05};}
  return {COLORS,nativeShape,blocked,coverage,fittedSize};
});
