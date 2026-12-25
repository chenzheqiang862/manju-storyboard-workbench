const test=require('node:test');
const assert=require('node:assert/strict');
globalThis.ProductionGeometry=require('../static/production_geometry.js');
const G=globalThis.ProductionGeometry,P=require('../static/previs_logic.js');
function scene(){const s=G.newShot();s.objects=[{id:'actor',kind:'character',name:'Actor',x:4,y:3,angle:350,height:1.7,width:.5,depth:.35}];return s;}
test('all pose presets have finite xyz joints, are independent copies',()=>{for(const n of ['stand','reach','walk','sit','kneel','lie','crouch']){const p=P.preset(n);assert.equal(p.length,15);assert.ok(p.every(x=>x.length===3&&x.every(Number.isFinite)));}const p=P.preset('stand');p[0][0]=3;assert.equal(P.preset('stand')[0][0],0);assert.ok(P.preset('sit')[0][1]<P.preset('stand')[0][1]);});
test('camera, actor and pose interpolation are non-mutating; shortest angle',()=>{const s=scene();P.putKey(s,0);s.camera.x=9;s.objects[0].x=8;s.objects[0].angle=10;s.objects[0].pose=P.preset('sit');P.putKey(s,1);const original=JSON.stringify(s),m=P.sample(s,.5);assert.equal(m.camera.x,6);assert.equal(m.objects[0].x,6);assert.equal(m.objects[0].angle,0);assert.equal(m.objects[0].pose[0][1],.4);assert.equal(JSON.stringify(s),original);P.applySample(s,0);assert.equal(s.camera.x,3);assert.equal(s.motion.length,2);});
test('sorted replacement, smooth motion and resizing clamp',()=>{const s=scene();s.camera.x=10;P.putKey(s,1);s.camera.x=2;P.putKey(s,0);s.camera.x=1;P.putKey(s,0);assert.deepEqual(P.keys(s).map(k=>k.time),[0,1]);s.motionEase='smooth';assert.ok(P.sample(s,.25).camera.x<3);s.room.width=5;assert.equal(P.sample(s,1).camera.x,5);});
test('pose import supports MediaPipe nested world landmarks, rejects invalid input',()=>{const l=Array.from({length:33},(_,i)=>({x:i%2?.2:-.2,y:i/33,z:0}));const p=P.poseFromMediaPipe({worldLandmarks:[l]});assert.equal(p.length,15);assert.ok(p.flat().every(Number.isFinite));assert.throws(()=>P.poseFromMediaPipe({worldLandmarks:[l.slice(0,2)]}));});
test('OTIO placeholders preserve planned shot order and frame duration without inventing files',()=>{const shots=[{id:'a',shot_code:'01',dialogue_text:'exact words'},{id:'b',shot_code:'02'}],doc={shots:{a:{duration:2.5},b:{duration:3.1}}};const t=P.otio(shots,doc,24),clips=t.tracks.children[0].children;assert.equal(t.OTIO_SCHEMA,'Timeline.1');assert.deepEqual(clips.map(x=>x.metadata.shot_id),['a','b']);assert.deepEqual(clips.map(x=>x.source_range.duration.value),[60,74]);assert.equal(clips[0].media_reference.OTIO_SCHEMA,'MissingReference.1');assert.equal(clips[0].metadata.dialogue,'exact words');});
test('motion prompt preserves source dialogue and excludes sample motion',()=>{const r=scene();r.staged=true;P.putKey(r,0);r.camera.x=7;P.putKey(r,1);const sh={id:'a',shot_code:'01',dialogue_text:'精确对白',dialogue_speaker:'主角'},doc={assets:[],shots:{a:r}};const out=G.promptForShots([sh],doc);assert.match(out,/动态预演关键帧/);assert.match(out,/「精确对白」/);r.sample=true;assert.doesNotMatch(G.promptForShots([sh],doc),/动态预演关键帧/);});

test('curve path goes through uneven-time keys and bends between, without mutating actors',()=>{
 const s=scene(); P.putKey(s,0);s.camera.x=7;s.camera.y=2;P.putKey(s,.3);s.camera.x=10;s.camera.y=6;P.putKey(s,1);
 const linear=P.sample(s,.65).camera;s.motionPath='curve';assert.equal(P.sample(s,.3).camera.x,7);assert.equal(P.sample(s,.3).camera.y,2);
 assert.notEqual(P.sample(s,.65).camera.y,linear.y);for(let i=0;i<=100;i++){const c=P.sample(s,i/100).camera;assert.ok(c.x>=0&&c.x<=s.room.width&&c.y>=0&&c.y<=s.room.depth);}
});
test('follow mode tracks moving character, look mode keeps authored camera and aims at target',()=>{
 const s=scene();P.putKey(s,0);s.objects[0].x=7;s.objects[0].y=4;s.camera.x=9;P.putKey(s,1);
 s.motionTarget='actor';s.motionFollow='follow';const a=P.sample(s,0),b=P.sample(s,.5);
 assert.equal(b.camera.x,b.objects[0].x+a.camera.x-a.objects[0].x);assert.equal(b.camera.y,b.objects[0].y+a.camera.y-a.objects[0].y);assert.equal(b.camera.tx,b.objects[0].x);
 s.motionFollow='look';assert.equal(P.sample(s,.5).camera.x,6);assert.equal(P.sample(s,.5).camera.tx,5.5);s.objects=[];assert.equal(P.sample(s,.5).camera.x,6);
});
test('camera presets generate bounded editable keys and preserve all original actor key times',()=>{
 const s=scene();P.putKey(s,0);s.objects[0].x=5;s.objects[0].pose=P.preset('walk');P.putKey(s,.4);s.objects[0].x=7;P.putKey(s,1);
 const original=JSON.stringify(s);
 for(const move of Object.keys(P.MOVES)){
   const result=P.makeMove(s,move,'actor',1),q={...s,...result};assert.ok(q.motion.length>=3&&q.motion.length<=24);
   for(const k of s.motion){const matched=q.motion.find(x=>x.time===k.time);assert.ok(matched);assert.equal(matched.objects.actor.x,k.objects.actor.x);assert.deepEqual(matched.objects.actor.pose,k.objects.actor.pose);}
   for(const k of q.motion){assert.ok(P.CAM.every(field=>field==='yaw'&&k.camera[field]===null||Number.isFinite(k.camera[field])));assert.ok(k.camera.x>=0&&k.camera.x<=s.room.width);}
   assert.ok(P.describeMotion(q,15).length);if(move.startsWith('orbit'))assert.equal(q.motionPath,'curve');
 }
 assert.equal(JSON.stringify(s),original);assert.throws(()=>P.makeMove(s,'follow','missing'),/人物/);
});
test('Chinese camera prompt describes actual push, zoom and tracking and duration',()=>{
 const s=scene();for(const [move,pattern] of [['push',/推进/],['zoomIn',/变焦拉近/],['follow',/跟拍Actor/]]){
 const q={...s,...P.makeMove(s,move,'actor',1)};const desc=P.describeMotion(q,15).join(' ');assert.match(desc,pattern);assert.match(desc,/0—15秒/);}
});

test('axis dragging projects pointer onto one axis; angle keyframes preserve wrapped rotations and elevation',()=>{const s=G.newShot();s.objects=[{id:'a',kind:'character',x:2,y:2,angle:0,height:1.7}];s.camera.yaw=170;s.camera.roll=170;P.putKey(s,0);s.camera.yaw=-170;s.camera.roll=-170;s.objects[0].elevation=2;P.putKey(s,1);const q=P.sample(s,.5);assert.ok(Math.abs(q.camera.yaw)===180);assert.ok(Math.abs(q.camera.roll)===180);assert.equal(q.objects[0].elevation,1);assert.equal(P.axisDragDelta(30,20,60,0,2),1);assert.equal(P.axisDragDelta(30,-40,0,0,2),1);assert.ok(P.describeMotion(s,15)[0].includes('横滚'));});
