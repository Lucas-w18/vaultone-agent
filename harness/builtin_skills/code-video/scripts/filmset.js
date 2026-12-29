// The film set of a brief, in blocks, and a camera that finds its own place. One module for everybody who shows the plan: mockup.html draws the pictures the
// models get, the phone app (gateway/static/plan.js) lets a person move things. Metres, y up. The set and the marks are the same for every shot, so a cut to
// another angle lands in the same room. It is a moving mock-up: frame(k) with k from 0 to 1 draws the shot's camera move and lets people walk or change
// their pose from "marks" to each mark's "to".
import * as T from "./three.module.js";
export{T};
const mix=(a,b,k)=>a+(b-a)*k,ease=x=>{x=Math.min(1,Math.max(0,x));return x*x*x*(10-15*x+6*x*x)};          // starts and stops without a jerk
// a smooth way through [k, value] points: at rest at both ends, never past a point (monotone cubic)
const through=p=>{const n=p.length,d=[],m=Array(n).fill(0);for(let i=0;i<n-1;i++)d.push((p[i+1][1]-p[i][1])/Math.max(1e-6,p[i+1][0]-p[i][0]));for(let i=1;i<n-1;i++)m[i]=d[i-1]*d[i]<=0?0:2*d[i-1]*d[i]/(d[i-1]+d[i]);
  return k=>{if(k<=p[0][0])return p[0][1];if(k>=p[n-1][0])return p[n-1][1];let i=0;while(k>p[i+1][0])i++;const h=p[i+1][0]-p[i][0],t=(k-p[i][0])/h,u=1-t;
    return p[i][1]*(1+2*t)*u*u+h*m[i]*t*u*u+p[i+1][1]*t*t*(3-2*t)-h*m[i+1]*t*t*u}};
const rad=Math.PI/180,mat=c=>{const m=new T.MeshStandardMaterial({roughness:.95});try{m.color.set(c)}catch{m.color.set("#999")}return m};
const add=(g,geo,c,x,y,z)=>{const m=new T.Mesh(geo,mat(c));m.position.set(x,y,z);m.castShadow=m.receiveShadow=true;g.add(m);return m};
// a thing made of rounded lumps, [x,y,z,rx,ry,rz] in shares of its box, as one mesh round the middle of the box
const lumps=p=>{const g=new T.BufferGeometry(),at=[],turn=[],tri=[];for(const[x,y,z,rx,ry,rz]of p.parts){const o=new T.SphereGeometry(1,24,16).scale(rx*p.w,ry*p.h,rz*p.d).translate(x*p.w,(y-.5)*p.h,z*p.d),n=at.length/3;
  at.push(...o.attributes.position.array);turn.push(...o.attributes.normal.array);for(const i of o.index.array)tri.push(i+n)}
  g.setAttribute("position",new T.Float32BufferAttribute(at,3));g.setAttribute("normal",new T.Float32BufferAttribute(turn,3));g.setIndex(tri);return g};
export const COLOURS=[["yellow","#f2c21a"],["blue","#2f66d8"],["red","#d43c34"],["green","#2f9e57"]];
// a dummy with a person's proportions, one colour, a nose to show where it looks. face 0 looks at +z, 90 at +x
// lie: 1 on the back, -1 on the face; swing: how far the legs go in a step; down: an animal's head at the floor, where a person reaches out
const REST={y:0,lean:0,arm:-.12,elbow:-.15,leg:0,knee:0,lie:0,swing:.42,down:0},POSE=Object.fromEntries(Object.entries({stand:{},walk:{lean:.05,elbow:-.35},run:{lean:.26,arm:-.2,elbow:-1.3,swing:.72},sit:{y:-.42,arm:-.3,elbow:-1.05,leg:-1.5,knee:1.5},floor:{y:-.83,lean:.14,arm:-1.1,elbow:0,leg:-2.3,knee:1.5},lean:{lean:.3,arm:-.95},reach:{lean:.08,arm:-1.25,down:1},
  startle:{lean:-.1,arm:-2.35},lie:{arm:-.1,lie:1},fall:{arm:-2.6,lie:-1}}).map(([k,v])=>[k,{...REST,...v}]));
// `heads`: how many heads high it is. A grown person has 7.5; a cartoon puppet of 2.7 over a person's bones was drawn with stilts for legs or as two bodies (12-23)
function dummy(c,tall=1.72,heads=7.5){
  const toon=heads<7,H=1.72/heads,q=toon?mix(.62,.95,(heads-2)/5):1,fat=toon?mix(1.5,1.05,(heads-2)/5):1,neck=1.47-.92*(1-q),bk=toon?(1.72-H*.96)/neck:1,hk=toon?H/.242:1;
  const g=new T.Group(),hip=new T.Group();g.add(hip);const cap=(r,l,x,y,z,to)=>add(to,new T.CapsuleGeometry(r,l,10,28),c,x,y,z),top=new T.Group();top.position.y=.92;hip.add(top);
  const trunk=add(top,new T.LatheGeometry([[0,-.07],[.09,-.06],[.135,-.02],[.14,.05],[.128,.15],[.145,.3],[.163,.41],[.158,.46],[.125,.505],[.07,.535],[0,.55]].map(p=>new T.Vector2(...p)),56),c,0,0,0);trunk.scale.set(1.14,1,.82);cap(toon?.05:.058,.06,0,.53,.01,top);const skull=new T.Group();top.add(skull);skull.position.set(0,toon?.53+H*.5/bk:.69,.015);if(toon)skull.scale.set(hk*1.3/fat,hk/bk,hk*1.1/(1+(fat-1)*.5));const head=add(skull,new T.SphereGeometry(.112,64,48),c,0,0,0);head.scale.set(.76,1.08,.92);const nose=add(skull,new T.ConeGeometry(.025,.06,10),c,0,-.01,.12);nose.rotation.x=Math.PI/2;g.userData.nose=nose;
  // an egg on a thin neck stretched a broad old man's face to its own shape: a jaw and ears (12-27)
  if(!toon){add(skull,new T.SphereGeometry(.074,64,48),c,0,-.052,.014).scale.set(.98,.95,.95);for(const s of[-1,1])add(skull,new T.SphereGeometry(.03,12,8),c,s*.086,-.012,-.005).scale.set(.3,1.05,.6)}
  // a bare ball was painted as a glass disc behind a smaller head, and a gap at the knee as the joint of a doll (12-24)
  if(toon)for(const s of[-1,1])add(skull,new T.SphereGeometry(.03,14,10),c,s*.088,-.015,0).scale.set(.7,1.15,.55);
  const J=[-1,1].map(s=>{const arm=new T.Group();arm.position.set(s*.16,.445,0);top.add(arm);const fore=new T.Group();fore.position.y=-.29;fore.rotation.order="YXZ";arm.add(fore);cap(.047,.2,0,-.13,0,arm);cap(.041,.19,0,-.12,0,fore);add(fore,new T.SphereGeometry(.05,14,10),c,0,-.3,.01).scale.set(.55,1.5,.9);
    const leg=new T.Group();leg.position.set(s*.1,.92,0);hip.add(leg);cap(.075,.3,0,-.22,0,leg);const shin=new T.Group();shin.position.y=-.45;leg.add(shin);cap(.058,.3,0,-.2,0,shin);if(toon){add(shin,new T.SphereGeometry(.07,14,10),c,0,0,0);cap(.066,.36,0,-.2,0,shin)}add(shin,new T.BoxGeometry(.09,.07,.24),c,0,-.435,.05);return{s,arm,fore,leg,shin}});g.hands=()=>J.reduce((v,j)=>v.add(j.fore.localToWorld(new T.Vector3(0,-.31,.01))),new T.Vector3()).multiplyScalar(.5);
  g.scale.setScalar(tall/1.72);g.userData.head=hk;
  if(toon){hip.scale.set(fat,bk,1+(fat-1)*.5);for(const{arm,leg}of J){arm.scale.y=.8;leg.scale.y=q}}
  // v: the numbers of a pose; steps: metres walked so far, gait: 0 standing to 1 walking. A foot goes back as fast as the body goes forward, or it skates
  const stride=.9*(toon?q*bk:1)*tall/1.72;
  g.pose=(v,steps=0,gait=0,breath=0,yaw=0)=>{const w=gait*Math.sin(steps/(2*stride*Math.sin(v.swing))*Math.PI),far=v.swing/.42;
    const low=toon?v.y*Math.max(0,.92*q*bk-.47)/.45:v.y;hip.position.y=low-(toon?.92*(1-q)*bk:0)+Math.abs(w)*.02;top.rotation.x=v.lean+breath*.014;skull.rotation.y=yaw*rad;for(const{s,arm,fore,leg,shin}of J){fore.rotation.set(v.elbow,v.elbow*s*.4,0);arm.rotation.set(v.arm-w*s*.4*far,0,s*(g.userData.busy?-.28:.07));leg.rotation.x=v.leg+w*s*v.swing;shin.rotation.x=v.knee+Math.max(0,-w*s)*.35*far}
    const lie=v.lie;g.rotation.order="YXZ";g.rotation.x=-Math.PI/2*lie;g.userData.lie=lie;g.userData.sits=v.leg<-.5;g.userData.eye=((toon?1.72-H*.55:1.62)+low)*tall/1.72};
  g.pose(POSE.stand);return g}
// an animal on four legs, by the same poses: sit is on the haunches, lie with the legs folded and the head up, reach with the head down to eat or sniff.
// leg, long, thick, head, ear (height, width), tail (length, thickness), nose: metres of a grown one; rise: how steeply it sits. `tall` is the height of its back
const BEASTS={cat:{leg:.2,long:.27,thick:.068,head:.05,ear:[.05,.024],tail:[.3,.013],nose:.022},dog:{leg:.42,long:.5,thick:.12,head:.085,ear:[.07,.035],tail:[.32,.018],nose:.075},mouse:{leg:.014,long:.045,thick:.0155,head:.0125,ear:[.012,.0085],tail:[.075,.0016],nose:.009,rise:.05}};
function beast(c,kind,tall){
  const a=BEASTS[kind],H=a.leg+a.thick,g=new T.Group(),trunk=new T.Group(),neck=new T.Group();g.add(trunk,neck);const R=a.thick,ball=(r,to,x,y,z)=>add(to,new T.SphereGeometry(r,20,14),c,x,y,z);
  const barrel=add(trunk,new T.CapsuleGeometry(R,a.long*.8,8,18),c,0,0,a.long*.5);barrel.rotation.x=Math.PI/2;ball(R*1.08,trunk,0,-R*.02,a.long*.03).scale.set(1,1.04,1.15);ball(R*1.02,trunk,0,-R*.06,a.long).scale.set(.95,1.06,1);
  const throat=add(g,new T.CylinderGeometry(R*.52,R*.72,1,14),c,0,0,0),h=a.head;ball(h,neck,0,0,0).scale.set(1,.9,1.02);const snout=ball(h*.5,neck,0,-h*.3,h*.72);snout.scale.set(1,.75,.6+a.nose/h);const nose=ball(h*.14,neck,0,-h*.18,h*1.02+a.nose*.55);g.userData.nose=nose;
  for(const s of[-1,1]){const e=kind==="mouse"?ball(a.ear[1],neck,s*h*.75,h*.8,-h*.1):add(neck,new T.ConeGeometry(a.ear[1],a.ear[0],12),c,s*h*.58,h*.98,-h*.08);if(kind==="mouse")e.scale.set(1,1,.3);else{e.rotation.z=-s*.22;e.scale.z=.5}}
  const tail=[...Array(26)].map((_,i)=>ball(a.tail[1]*(1-.3*i/25),g,0,0,0));
  const J=[[-1,1],[1,1],[-1,0],[1,0]].map(([s,front])=>{const leg=new T.Group(),low=new T.Group();g.add(leg);const L=a.leg,t=R*(front?.3:.36);add(leg,new T.CapsuleGeometry(t,L*.5,6,12),c,0,-L*.25,0);if(!front)ball(R*.62,leg,0,-L*.08,0).scale.set(.6,1.15,1);
    low.position.y=-L*.5;leg.add(low);add(low,new T.CapsuleGeometry(t*.78,L*.42,6,12),c,0,-L*.23,0);ball(t*1.05,low,0,-L*.46,t*.5).scale.set(1,.6,1.5);return{s,front,leg,low}});
  const k=(tall||H)/H,up=new T.Vector3(0,1,0),v3=(x,y,z)=>new T.Vector3(x,y,z);g.scale.setScalar(k);g.userData.head=h/.13;g.userData.near=h*k;g.userData.four=kind;g.hands=()=>neck.localToWorld(v3(0,-h*.4,h));
  g.pose=(v,steps=0,gait=0,breath=0,yaw=0)=>{const lie=Math.min(1,Math.abs(v.lie)),sit=Math.min(1,Math.max(0,-v.leg/1.5))*(1-lie),down=v.down*(1-lie)*(1-sit),st=1-lie-sit,L=a.leg,w=steps/(2*L*Math.sin(v.swing))*Math.PI,run=Math.max(0,(v.swing-.42)/.3);
    const pitch=(a.rise??.66)*sit-.1*down,hy=st*L+(lie+sit)*R*1.02+Math.abs(Math.sin(w))*gait*L*.03,cy=hy+Math.sin(pitch)*a.long,cz=Math.cos(pitch)*a.long-a.long*.5;trunk.position.set(0,hy,-a.long*.5);trunk.rotation.x=-pitch;trunk.scale.setScalar(1+breath*.012);
    // the head: before the chest, over it when it sits, at the floor when it eats
    neck.position.set(0,mix(cy+R*(.75*st+1.35*sit+.85*lie)+h*.35,h*1.05,down),cz+R*(.95*st+.5*sit+.75*lie)+h*.6+down*R*.5);neck.rotation.set(down*.75,yaw*rad,0,"YXZ");
    const from=v3(0,cy,cz),to=neck.position,d=to.clone().sub(from);throat.position.copy(from).addScaledVector(d,.5);throat.scale.set(1,d.length(),1);throat.quaternion.setFromUnitVectors(up,d.clone().normalize());
    for(const{s,front,leg,low}of J){const phase=run>.5?(front?0:Math.PI*.8)+s*.25:(s>0)===!!front?0:Math.PI,q=w+phase,sw=gait*Math.sin(q)*v.swing,lift=gait*Math.max(0,Math.cos(q));
      if(front){const root=cy-R*.25;leg.position.set(s*R*.55,root,cz-R*.1+lie*R*.2);const reach=root/(L*(1-.02))*(1-lie)+lie*.8;leg.scale.set(1,reach,1);leg.rotation.x=-sw-lie*1.48;low.rotation.x=lift*.75}
      else{leg.position.set(s*R*(.6+.25*(sit+lie)),mix(hy,R*.95,sit+lie),-a.long*.5+(sit+lie)*R*.2);leg.scale.set(1,st+(1-st)*.8,1);leg.rotation.x=-sw-(sit+lie)*1.15;low.rotation.x=lift*.75+(sit+lie)*1.0;low.rotation.x=mix(low.rotation.x,-.42,sit+lie)}}
    // the tail: out and down behind it, or round it on the floor
    const N=tail.length-1,[len,thick]=a.tail,flat=sit+lie;for(let i=0;i<=N;i++){const u=i/N,p=v3(Math.sin(w*.5)*gait*len*.08*u,hy+R*.45-Math.sin(u*Math.PI*.85)*len*.3+u*u*len*.25,-a.long*.5-R*.9-u*len*.8),o=u*2.5,r=len*.36,f=v3(R*.4+Math.sin(o)*(r+R*.5),mix(R*.8,thick*1.2,Math.min(1,u*4)),-a.long*.5-R*.9+(1-Math.cos(o))*r*.9);tail[i].position.lerpVectors(p,f,flat)}
    g.rotation.order="YXZ";g.rotation.x=0;g.userData.lie=0;g.userData.sits=sit>.5;g.userData.eye=(neck.position.y+h*.1)*k};
  g.pose(POSE.stand);return g}
const TALL={"extreme wide shot":9,"wide shot":3.1,"medium shot":1.12,"medium close-up":.76,"close-up":.46,"extreme close-up":.2};
// a drawing board with the light and shadows every picture of the set has
export const board=options=>{const R=new T.WebGLRenderer({antialias:true,...options});R.shadowMap.enabled=true;R.shadowMap.type=T.PCFShadowMap;return R};
// R draws pictures of W x H, AR is the film's own shape. The result sets up shot n of a brief: `said` is what the camera found, frame(k) draws the moment k.
// quick looks round the set with fewer rays, for a hand that is still moving something: the far wall may come a moment late
export const filmset=(R,W,H,AR=W/H)=>(b,n,quick)=>{
  const s=b.shots[n],S=new T.Scene();S.background=new T.Color("#b9bec4");S.add(new T.HemisphereLight(0xffffff,0x8a8a8a,2.2));const L=new T.DirectionalLight(0xffffff,1.7);
  L.castShadow=true;L.shadow.mapSize.set(2048,2048);Object.assign(L.shadow.camera,{left:-9,right:9,top:9,bottom:-9});S.add(L,L.target);
  const solid=[],floor=add(S,new T.PlaneGeometry(80,80),"#a7a39c",0,0,0);floor.rotation.x=-Math.PI/2;
  for(const p of b.set||[]){const m=add(S,p.parts?lumps(p):p.round?new T.CylinderGeometry(p.w/2,p.w/2,p.h,28):new T.BoxGeometry(p.w,p.h,p.d),p.colour,p.x,(p.y||0)+p.h/2,p.z);m.rotation.y=(p.turn||0)*rad;m.userData.thing=p.thing||"";m.userData.exact=!!p.parts;m.userData.wall=p.h>=2.2&&Math.min(p.w,p.d)<=.5;if(p.only&&!p.only.includes(n+1))m.visible=false;solid.push(m)}
  const blocks=[...solid];                                      // all of them, in the order of the brief: some are taken away below
  const marks=s.marks,folk=marks.map((m,i)=>{const id=b.cast.findIndex(c=>c.id===m.who),own=b.cast[id]||{},paint=(own.paint||COLOURS[Math.max(0,id)%4])[1],g=BEASTS[own.body]?beast(paint,own.body,m.tall||own.tall):dummy(paint,m.tall||own.tall||1.72,own.heads);S.add(g);g.userData.busy=s.hands;return g});
  const held=p=>s.hands&&p==="stand"?"reach":p;                // a shot of hands: they are held out and together, not hanging down
  // where everybody is at moment k of the shot: from the mark through its "path" (moments [{k, x, z, y, face, pose, look}]) to its "to". Without a path a walk takes
  // the whole shot and a change of pose its middle. Everything is one smooth curve: a turn in one frame or a dead stop is a jump in the finished film
  const long=Math.max(1,s.seconds||5),plans=marks.map((m,i)=>{const o={...m,...m.to},far=Math.hypot(o.x-m.x,o.z-m.z),goes=far>.15,mid=(m.path||[]).filter(p=>p.k>0&&p.k<1).sort((a,b)=>a.k-b.k);let last={...m,k:0};
    const keys=[last,...mid.map(p=>last={...last,...p}),{...last,...m.to,k:1}];if(!mid.length&&!goes){keys[0]={...m,k:.12};keys[1].k=.72}
    let was=m.face||0;const near=v=>was+=((v-was)%360+540)%360-180,yaw=[[keys[0].k,was]];if(!mid.length&&goes){const to=near(Math.atan2(o.x-m.x,o.z-m.z)/rad);yaw.push([.14,to],[.86,to],[1,near(o.face??m.face??0)])}else for(const p of keys.slice(1))yaw.push([p.k,near(p.face||0)]);
    const line=f=>through(keys.map(p=>[p.k,f(p)])),pose=Object.fromEntries(Object.keys(REST).map(n=>[n,line(p=>(POSE[held(p.pose)]||POSE.stand)[n])]));
    const ways=!mid.length&&goes?k=>{const r=.16,v=1/(1-r);return k<r?v*k*k/(2*r):k>1-r?1-v*(1-k)**2/(2*r):v*(k-r/2)}:null,x=ways?k=>mix(m.x,o.x,ways(k)):line(p=>p.x),z=ways?k=>mix(m.z,o.z,ways(k)):line(p=>p.z);        // off, even speed, on
    const N=240,sum=[0];for(let j=1;j<=N;j++)sum.push(sum[j-1]+Math.hypot(x(j/N)-x((j-1)/N),z(j/N)-z((j-1)/N)));const gone=k=>{const t=Math.min(N-1e-6,Math.max(0,k*N)),j=t|0;return mix(sum[j],sum[j+1],t-j)};
    const quickly=k=>(gone(Math.min(1,k+.02))-gone(Math.max(0,k-.02)))/((Math.min(1,k+.02)-Math.max(0,k-.02))*long),size=folk[i].scale.y;
    return{x,z,y:line(p=>p.y||0),yaw:through(yaw),look:line(p=>p.look||0),pose,gone,gait:k=>ease(quickly(k)/(.3*size)),far:sum[N]}});
  const place=k=>folk.forEach((g,i)=>{const p=plans[i],v=Object.fromEntries(Object.entries(p.pose).map(([n,f])=>[n,f(k)]));g.position.set(p.x(k),p.y(k),p.z(k));g.rotation.y=p.yaw(k)*rad;
    g.pose(v,p.gone(k),p.gait(k)*(1-Math.abs(v.lie)),Math.sin(k*long*1.7+i),p.look(k));g.updateMatrixWorld(true);if(g.userData.four){g.position.y-=new T.Box3().setFromObject(g,true).min.y-p.y(k);g.updateMatrixWorld(true)}else if(v.lie){const low=new T.Box3().setFromObject(g,true).min.y-p.y(k);g.position.y-=Math.min(0,low);g.updateMatrixWorld(true)}});place(0);
  S.updateMatrixWorld(true);
  // a block that goes through somebody's head was only meant roughly: a roof too low, a shelf too deep
  for(const g of folk)for(const p of solid)if(new T.Box3().setFromObject(p).expandByScalar(g.userData.four?0:.13).containsPoint(g.localToWorld(new T.Vector3(0,g.userData.eye/g.scale.y,.02))))p.visible=false;
  for(let i=solid.length-1;i>=0;i--)if(!solid[i].visible)solid.splice(i,1);
  const eye=g=>g.localToWorld(new T.Vector3(0,g.userData.eye/g.scale.y,.02)),spot=g=>s.hands?g.hands():eye(g);          // what the picture is about
  let tall=(TALL[s.size]||1.12)*(AR<1&&s.size==="close-up"?1.4:1);const wide=s.size.includes("wide"),crown=Math.max(1,...folk.map(g=>g.userData.head||1)),shoulder=s.angle==="over the shoulder",apart=(a,b)=>Math.hypot(a.x-b.x,a.z-b.z);
  if(crown>1&&!wide&&!s.hands&&folk.length)tall*=s.size.includes("close-up")?Math.max(1,crown*.8):1+(crown-1)*.35;             // a big head needs a wider close-up
  // a wide shot shows everybody in it, also those it isn't about, unless they would all get tiny
  const about=folk.filter((_,i)=>marks[i].lead),near2=(Math.max(0,...folk.flatMap(a=>folk.map(b=>apart(a.position,b.position))))+.75)/(AR)<tall*1.6,main=about.length&&!(wide&&!shoulder&&near2)?about:folk;
  // two people who deal with each other have a line between them. The camera stays on its front side for the whole film: left stays left, and each
  // looks towards the other across the cut, also when only one of them is in the picture
  const front=(a,b)=>{const d=Math.atan2(b.x-a.x,b.z-a.z)/rad+90;return Math.cos(d*rad)<0?d+180:d},to=(a,b)=>Math.cos(Math.atan2(b.x-a.x,b.z-a.z)-(a.face||0)*rad)>.26,last={};
  for(const q of b.shots.slice(0,n+1))for(const m of q.marks||[])last[m.who]=q===s?m:{...m,...m.to};
  const me=marks[folk.indexOf(main[0])],you=me&&Object.values(last).filter(o=>o.who!==me.who&&apart(o,me)>.2&&(to(me,o)||to(o,me))).sort((a,b)=>apart(a,me)-apart(b,me))[0],line=you?front(me,you):null;
  const c=new T.PerspectiveCamera(30,AR,.05,300);c.filmGauge=36;c.setFocalLength(s.lens||b.lens||40);
  // a face from half a metre has a big nose and small ears. A close picture is taken from 1.2 m with a longer lens, unless somebody holds the camera
  if(main.length&&!shoulder&&!s.lens&&!s.camera&&!["selfie","pov","fpv"].includes(s.move)){const d=tall/2/Math.tan(c.fov*rad/2);if(d<1.2)c.setFocalLength(Math.min(135,c.getFocalLength()*1.2/d))}
  c.updateProjectionMatrix();const half=Math.tan(c.fov*rad/2);
  let mid=new T.Vector3(),look=0,opposite=false;if(main.length){main.forEach(g=>mid.add(spot(g)));mid.divideScalar(main.length);
    const v=new T.Vector3();main.forEach(g=>v.add(new T.Vector3(Math.sin(g.rotation.y),0,Math.cos(g.rotation.y))));look=v.length()>.25*main.length?Math.atan2(v.x,v.z)/rad:null;
    if(look===null){look=front(main[0].position,main[1].position);opposite=true}
  }else mid.set(0,1.2,0);
  // nobody in the shot, and it names a thing of the set: then that thing is the picture
  const words=t=>new Set(String(t||"").toLowerCase().match(/[a-z]{3,}/g)||[]),said=words(s.focus),alike=m=>{const w=words(m.userData.thing);return[...w].filter(x=>said.has(x)).length/Math.max(1,w.size)};
  const thing=!main.length&&!s.hands&&said.size?solid.filter(m=>m.visible&&!m.userData.wall&&alike(m)>=.5).sort((x,y)=>alike(y)-alike(x))[0]:null,FILL={"extreme close-up":1.05,"close-up":1.5,"medium close-up":2.2,"medium shot":3.2};
  if(thing){const o=new T.Box3().setFromObject(thing),z=o.getSize(new T.Vector3());o.getCenter(mid);tall=Math.max(z.y,Math.max(z.x,z.z)/AR)*(FILL[s.size]||5);look=thing.rotation.y/rad}
  const two=main.length>1&&!shoulder;if(s.hands)tall=Math.max(tall,.4);
  // people side by side must fit; a tall picture gets its height from its width
  if(!main.length&&!thing)tall=Math.max(tall,s.size==="extreme wide shot"?9:3.6);
  // the first is the one wanted. One person looks past the camera, not into it, unless the shot says so; two who face each other are seen from the side as they are
  const toUs=["selfie","pov"].includes(s.move)||/\b(at us|the camera|the lens)\b/i.test(`${s.start||""} ${s.action||""}`);
  const steps=s.angle==="from behind"?[180,155,205,130,230]:s.angle==="side view"&&!opposite?[90,-90,75,-75,105,-105]:two||toUs||s.angle==="overhead"?[0,14,-14,28,-28,42,-42,180,160,-160]:[24,-24,38,-38,10,-10,55,-55,72,-72,0,100,-100,140,-140];
  const ray=new T.Raycaster(),q=new T.Vector3(),cost=[];
  // a prop the shot speaks of belongs in the picture with the face: automatic cameras left the thing the story is about outside 2 shots of 5 (12-23). A close-up of a face stays one
  const told=[s.start,s.action,s.end,s.focus].join(" ").toLowerCase(),named=(b.props||[]).map(p=>p.thing).filter(t=>t&&told.includes(t.toLowerCase())).map(t=>solid.find(m=>m.userData.thing===t)).filter(Boolean),
    both=main.length&&!s.hands&&!shoulder&&(s.camera||!/close-up/.test(s.size))&&!["selfie","pov"].includes(s.move)?named:[],must=[];
  if(both.length){for(const m of both){const o=new T.Box3().setFromObject(m);for(const x of[o.min.x,o.max.x])for(const y of[o.min.y,o.max.y])for(const z of[o.min.z,o.max.z])must.push(new T.Vector3(x,y,z))}
    for(const g of main){const e=spot(g);must.push(e.clone().setY(e.y+.2*crown),e.clone().setY(e.y-.4*crown))}}
  const out=(P,A,room,points=must)=>{c.position.copy(P);c.lookAt(A);c.updateMatrixWorld(true);return points.some(v=>{q.copy(v).project(c);return Math.abs(q.x)>room||Math.abs(q.y)>room||q.z>1})};
  // from low down a counter or table can hide the face: then not quite so low
  if(!s.camera)for(const low of s.angle==="low angle"?[.42,.24,.1]:[.42])for(const off of steps){
    let a=((s.angle==="overhead"&&line!==null?line:look)+off)*rad,h=tall;
    if(main.length>1&&two){const ax=new T.Vector3(Math.cos(a),0,-Math.sin(a)),across=v=>{const at=main.map(g=>spot(g).dot(v));return Math.max(...at)-Math.min(...at)},need=(across(ax)+across(new T.Vector3(Math.sin(a),0,Math.cos(a)))*.5+.75)/(AR);h=Math.max(h,need)}
    const e=mid.clone();e.y=wide?Math.max(.4,h*.5-.12):mid.y+.11*crown-(h*.5-h*.09);                // eyes sit about a third from the top
    if(s.size==="extreme close-up"||s.hands||thing)e.y=mid.y;
    const d=Math.max(.5,h/2/half),p=new T.Vector3(e.x+Math.sin(a)*d,e.y,e.z+Math.cos(a)*d);let aim=e.clone();
    if(s.angle==="eye level"||s.angle==="from behind"||s.angle==="side view")p.y=mix(e.y,mid.y,.7);
    if(s.angle==="low angle")p.y=Math.max(.12,e.y-d*low);
    if(s.angle==="high angle"||s.hands&&s.angle!=="low angle")p.y=e.y+d*.62;
    if(s.angle==="overhead"){p.set(e.x+Math.sin(a)*.01,e.y+d+.6,e.z+Math.cos(a)*.01);c.up.set(-Math.sin(a),0,-Math.cos(a))}else c.up.set(0,1,0);
    let wider=0;if(must.length&&s.angle!=="overhead"){const m=new T.Box3().setFromPoints(must).getCenter(new T.Vector3()),up=p.y-aim.y;aim=wide?aim.setX(m.x).setZ(m.z):m;const dir=new T.Vector3(Math.sin(a),0,Math.cos(a));
      for(let far=d;;far*=1.08){p.copy(aim).addScaledVector(dir,far);p.y+=Math.max(up,.16*far);if(!out(p,aim,.88)||++wider>14)break}}
    let near=null;if(s.angle==="over the shoulder"){near=folk.find(g=>!main.includes(g))||(folk.length>1?folk[1]:null);const to=main[0];if(near&&near!==to){const A=eye(near),B=eye(to),v=B.clone().sub(A).setY(0).normalize(),side=new T.Vector3(v.z,0,-v.x).multiplyScalar(off<0?-.42:.42);
      p.copy(A).addScaledVector(v,-1.05).add(side);p.y=A.y+.08;aim=B.clone().addScaledVector(side,-.12);aim.y-=.12}}
    let bad=Math.abs(Math.abs(off)-steps[0])*.012+(.42-low)*.9;if(line!==null&&(p.x-me.x)*Math.sin(line*rad)+(p.z-me.z)*Math.cos(line*rad)<(shoulder?0:.2*apart(p,me)))bad+=1.1;
    for(const g of main)for(const y of[0,-.32]){q.copy(spot(g));q.y+=y;const v=q.clone().sub(p),far=v.length();ray.set(p,v.normalize());ray.far=far-.2;const hit=ray.intersectObjects(solid,false).filter(x=>!(x.object.userData.wall&&x.distance<far*.8&&(x.object.userData.skip=true)));if(hit.length)bad+=y?.35:1.5}
    bad+=wider*.05;for(const m of both){const o=new T.Box3().setFromObject(m),v=o.getCenter(new T.Vector3()).sub(p),far=v.length();ray.set(p,v.normalize());ray.far=far;const hit=ray.intersectObjects([...solid.filter(x=>x.visible),...folk],true).filter(x=>!x.object.userData.wall)[0];if(hit&&hit.object!==m)bad+=1.2}
    if(thing){const v=mid.clone().sub(p),far=v.length();ray.set(p,v.normalize());ray.far=far;const hit=ray.intersectObjects(solid.filter(m=>m.visible),false)[0];if(hit&&hit.object!==thing)bad+=1.5}
    for(const m of solid){const o=new T.Box3().setFromObject(m).expandByScalar(.12);if(o.containsPoint(p))bad+=2}
    cost.push({bad,p,aim,off,up:c.up.clone()})}
  const vec=a=>new T.Vector3(...a);
  // a camera placed by hand is obeyed: {at, aim} where the shot starts, "to" {at, aim} where it ends. Without "to" the named move goes on from there
  const best=s.camera?{p:vec(s.camera.at),aim:vec(s.camera.aim),up:new T.Vector3(0,1,0),off:0,bad:0}:cost.reduce((a,b)=>b.bad<a.bad?b:a);c.up.copy(best.up);c.position.copy(best.p);c.lookAt(best.aim);
  // whatever still hides a face or holds the camera is taken off the set: a car's roof, a wall, a shelf
  for(const m of solid){const o=new T.Box3().setFromObject(m).expandByScalar(.1);if(o.containsPoint(best.p)){m.visible=false;continue}
    for(const g of main){q.copy(spot(g));const v=q.clone().sub(best.p),far=v.length();ray.set(best.p,v.normalize());ray.far=far-.18;if(ray.intersectObject(m).length)m.visible=false}}
  // a studio wall between the camera and the scene is taken away, as on a real set
  for(const m of solid)if(m.userData.wall&&main.length){const v=mid.clone().sub(best.p),far=v.length();ray.set(best.p,v.normalize());ray.far=far-.15;if(ray.intersectObject(m).length)m.visible=false}
  L.position.set(best.p.x+3,7,best.p.z+3);L.target.position.set(mid.x,0,mid.z);
  // the camera move, starting from the framing above
  const p0=best.p.clone(),a0=best.aim.clone(),v0=p0.clone().sub(a0),dist=v0.length(),right=new T.Vector3().crossVectors(c.up,v0).normalize(),spin=new T.Vector3(0,1,0),who=about[0]||main[0];
  let lid=1e9;                                                  // under the ceiling, once there is one: a crane went through it and saw nothing else
  let way=1,big=1;                                              // which way round, and how far, the camera travels
  const upright=(P,A)=>Math.hypot(P.x-A.x,P.z-A.z)<1e-3?c.up.set(0,0,-1):c.up.set(0,1,0);if(s.camera)upright(p0,a0);
  // between two cameras placed by hand: round what it looks at when the side changes, so it never cuts through the middle
  const byHand=(k,to)=>{const e=ease(k),p1=vec(to.at),a1=vec(to.aim),A=a0.clone().lerp(a1,e),u=v0,v=p1.sub(a1),r=Math.hypot(u.x,u.z),q=Math.hypot(v.x,v.z),P=A.clone();
    if(r<.05||q<.05)P.add(u.clone().lerp(v,e));else{const from=Math.atan2(u.x,u.z),turn=((Math.atan2(v.x,v.z)-from)/rad+540)%360-180,a=from+turn*rad*e,far=mix(r,q,e);P.add(new T.Vector3(Math.sin(a)*far,mix(u.y,v.y,e),Math.cos(a)*far))}
    P.y=Math.max(.1,P.y);upright(P,A);return[P,A]};
  const walks=who&&plans[folk.indexOf(who)].far>.2;               // asked once for the shot: asked in every frame, the camera jumped after 20 cm (12-24)
  const move=k=>{place(k);if(s.camera?.to)return byHand(k,s.camera.to);const e=ease(k)*big,P=p0.clone(),A=a0.clone(),drift=new T.Vector3();if(who){place(0);drift.copy(who.position);place(k);drift.subVectors(who.position,drift);drift.y=0}
    const M=s.move,round=d=>P.copy(v0).applyAxisAngle(spin,d*rad*way).add(A);
    if(M==="push in"){if(who&&!s.hands&&!shoulder&&!thing&&!must.length){const up=Math.max(0,eye(who).y-A.y)*.75*e;A.y+=up}P.copy(A).addScaledVector(v0,1-.32*e)}else if(M==="pull back")P.copy(A).addScaledVector(v0,1+.45*e);
    else if(M==="side tracking"){const d=walks?drift:right.clone().multiplyScalar(-Math.min(1.2,dist*.4)*e*way);P.add(d);A.add(d)}
    else if(M==="backward tracking"){P.add(drift);A.add(drift)}
    else if(M==="arc 180")round(-60*e);else if(M==="arc 360")round(-120*e);else if(M==="pendulum")round(-22*big*Math.sin(k*Math.PI*2));
    else if(M==="crane up"||M==="vertical arc")P.y+=dist*.55*e;else if(M==="crane down")P.y+=dist*.45*(1-ease(k))*big;
    else if(M==="drone"||M==="fpv"){P.copy(A).addScaledVector(v0,1-.4*k*big);if(M==="drone")P.y+=.6*dist*(1-e*.4);else c.up.set(Math.sin(k*7)*.09,1,0)}
    else if(M==="pov"||M==="selfie"||M==="handheld"){if(M==="pov")P.copy(A).addScaledVector(v0,1-.25*k*big);const r=Math.min(2,dist);P.addScaledVector(right,Math.sin(k*9)*.018*r);P.y+=Math.sin(k*13+1)*.012*r;A.addScaledVector(right,Math.sin(k*7+2)*.01)}
    if(!["side tracking","backward tracking"].includes(M)&&drift.length()>.05){A.addScaledVector(drift,.7);if(M!=="static")P.addScaledVector(drift,.35)}
    if(s.camera&&M==="crane down")P.y-=dist*.45*big;if(s.camera&&M==="drone")P.y-=.6*dist;             // these two start above the framing: not above a camera placed by hand
    P.y=Math.max(.1,Math.min(lid,P.y));return[P,A]};
  // walk the whole way first: a path through a wall, or one that loses the faces, is turned round or made shorter
  // a push in ended with half a forehead: a head that is whole at the start stays whole, or the way is shorter. So does the thing the shot is about: the
  // camera rose to the face and the product slid out below (12-27)
  const capped=g=>{q.copy(eye(g));q.y+=.55*.23*(g.userData.head||1)*g.scale.y;q.project(c);return Math.abs(q.y)>1||Math.abs(q.x)>1},whole=k=>{const[P,A]=move(k);c.position.copy(P);c.lookAt(A);c.updateMatrixWorld(true);return main.filter(g=>!capped(g))},first=s.hands?[]:whole(0);
  const kept=must.filter(v=>!out(...move(0),.98,[v]));            // one corner outside from the start hid that all the others left
  // counted by how much of it leaves: one corner at the edge weighed as much as the whole bear, and the longest way won (12-27)
  const standing=solid.filter(o=>o.visible),lost=()=>{let n=0;for(let i=1;i<=8;i++){const[P]=move(i/8);for(const o of standing)if(new T.Box3().setFromObject(o).expandByScalar(.15).containsPoint(P))n+=3;
      for(const g of main){q.copy(spot(g));const v=q.clone().sub(P),far=v.length();ray.set(P,v.normalize());ray.far=Math.max(.05,far-.18);if(ray.intersectObjects(standing,false).length)n++}if(kept.length){const at=move(i/8);n+=4*kept.filter(v=>out(...at,.98,[v])).length/kept.length}if(first.length>whole(i/8).filter(g=>first.includes(g)).length)n++}return n};
  let least=1e9,pick=[1,1];if(!s.camera?.to)for(const b of[1,.7,.45,.25])for(const w of[1,-1]){way=w;big=b;const n=lost()+(1-b)*1.5+(w<0?.1:0);if(n<least){least=n;pick=[w,b]}}[way,big]=pick;
  const aim=k=>{const[P,A]=move(k);c.position.copy(P);c.lookAt(A);return[P,A]},film={},frame=film.frame=k=>{aim(k);R.render(S,c)};
  // a room goes on behind the camera's usual side: where a view ends in nothing, its far wall stands there
  const sees=()=>{const n={},R2=new T.Raycaster(),all=[...solid.filter(o=>o.visible),floor];let open=0,total=0;c.updateMatrixWorld(true);
    const far=quick?3:1;for(let y=-.92;y<1;y+=.115*far)for(let x=-.95;x<1;x+=.095*far){R2.setFromCamera(new T.Vector2(x,y),c);total++;const man=R2.intersectObjects(folk,true)[0],hit=R2.intersectObjects(all,false)[0];
      if(man&&(!hit||man.distance<hit.distance))continue;if(!hit||hit.distance>14){open++;continue}const t=hit.object===floor?"floor":hit.object.userData.thing;if(t){(n[t]??=[0,0])[0]++;n[t][1]+=x}}
    // a real product: its box in the picture, [left, top, right, bottom] from 0 to 1, to draw it again from its photo
    const box=thing=>{const o=solid.find(o=>o.userData.exact&&o.userData.thing===thing);if(!o)return{};const v=o.geometry.attributes.position,xs=[],ys=[];
      for(let i=0;i<v.count;i+=3){q.fromBufferAttribute(v,i).applyMatrix4(o.matrixWorld).project(c);xs.push((q.x+1)/2);ys.push((1-q.y)/2)}
      return{box:[Math.min(...xs),Math.min(...ys),Math.max(...xs),Math.max(...ys)].map(v=>+v.toFixed(4))}};
    return{open:+(open/total).toFixed(2),things:Object.entries(n).map(([thing,[k,x]])=>({thing,share:+(k/total).toFixed(3),side:x/k<-.33?"left":x/k>.33?"right":"middle",x:+((x/k+1)/2).toFixed(3),...box(thing)})).filter(o=>o.share>.012||o.share>.002&&(b.props||[]).some(p=>p.thing===o.thing)).sort((a,b)=>b.share-a.share)}};
  aim(0);let view=sees();const walls=solid.filter(o=>o.userData.wall);
  if(walls.length&&view.open>.12&&main.length){const dir=mid.clone().sub(c.position).setY(0).normalize(),w=add(S,new T.PlaneGeometry(40,4.2),"#"+walls[0].material.color.getHexString(),mid.x+dir.x*3.4,2.1,mid.z+dir.z*3.4);
    w.lookAt(c.position.x,2.1,c.position.z);w.material.side=T.DoubleSide;w.userData.thing="far wall of the room";solid.push(w);S.updateMatrixWorld(true);view=sees()}
  // a room has a ceiling, or it rains in: the picture models took the empty top for a night sky. Only the film camera sees it (layer 1), so the set stays open from above
  let roof=null;const turned=o=>{const z=new T.Box3().setFromObject(o).getSize(new T.Vector3());return z.x>z.z};
  if(walls.some(turned)&&walls.some(o=>!turned(o))&&!/\b(street|alley|yard|courtyard|garden|field|forest|beach|roof(top)?|terrace|balcony|outside|outdoors?|open air)\b/i.test(b.place?.look||"")){
    const o=new T.Box3();walls.forEach(w=>o.expandByObject(w));const top=o.max.y;if(p0.y<top-.1){lid=Math.max(p0.y,top-.25);for(const k of[0,.5,1])o.expandByPoint(move(k)[0]);o.expandByScalar(1);const z=o.getSize(new T.Vector3()),at=o.getCenter(new T.Vector3());
      roof=add(S,new T.PlaneGeometry(z.x,z.z),"#8f8b82",at.x,top,at.z);roof.rotation.x=Math.PI/2;roof.castShadow=false;roof.material.side=T.DoubleSide;roof.layers.set(1);roof.userData.thing="ceiling";c.layers.enable(1);place(0);aim(0);
      S.updateMatrixWorld(true);c.updateMatrixWorld(true);const up=new T.Raycaster();up.layers.enable(1);view.ceiling=[-.6,0,.6].some(x=>{up.setFromCamera(new T.Vector2(x,.92),c);return up.intersectObjects([...solid.filter(m=>m.visible),roof],false)[0]?.object===roof})}}
  // The set from outside: the film camera at work, its way in blue, what it sees in gold. outside() once, it finds a free corner for the film's own
  // picture; then look(k). The film has the shape AR, this view may have another.
  const flat=c=>new T.MeshBasicMaterial({color:c});
  const machine=()=>{const rig=new T.Group(),bar=(a,b)=>{const m=new T.Mesh(new T.CylinderGeometry(.007,.007,a.distanceTo(b),6),flat("#f2b81f"));m.position.copy(a).add(b).multiplyScalar(.5);m.quaternion.setFromUnitVectors(new T.Vector3(0,1,0),b.clone().sub(a).normalize());rig.add(m)};
    add(rig,new T.BoxGeometry(.15,.2,.24),"#16161a",0,0,.16);add(rig,new T.CylinderGeometry(.055,.055,.16,24),"#16161a",0,0,-.02).rotation.x=Math.PI/2;
    const y=half*.62,x=y*AR,far=[[-x,-y],[x,-y],[x,y],[-x,y]].map(v=>new T.Vector3(...v,-.62));far.forEach((p,i)=>{bar(new T.Vector3(0,0,-.1),p);bar(p,far[(i+1)%4])});S.add(rig);return rig};
  const path=()=>{const way=[];for(let i=0;i<=40;i++)way.push(move(i/40)[0]);return way};
  const trail=way=>{if(!way.some(p=>p.distanceTo(way[0])>.05))return null;const m=new T.Mesh(new T.TubeGeometry(new T.CatmullRomCurve3(way),120,.012,8),flat("#19b8ea"));S.add(m);return m};
  film.outside=()=>{const rig=machine(),way=path(),seen=[];for(const k of[0,1]){place(k);for(const g of folk)for(const h of[.1,1.7])seen.push(g.position.clone().setY(g.position.y+h))}
    trail(way);
    const all=[...way,...seen],box=new T.Box3().setFromPoints(all),m0=box.getCenter(new T.Vector3()),o=new T.PerspectiveCamera(30,W/H,.05,300);o.filmGauge=36;o.setFocalLength(35);
    const th=Math.tan(o.fov*rad/2),tw=th*W/H,from=way[0].clone().sub(folk.length?mid:m0).setY(0);if(from.length()<.1)from.set(0,0,1);from.normalize();let best=null;
    for(const a of[55,-55,75,-75,40,-40]){const d=from.clone().applyAxisAngle(spin,a*rad);d.y=.6;d.normalize();const r=new T.Vector3().crossVectors(spin,d).normalize(),u=new T.Vector3().crossVectors(d,r);
      const need=Math.max(3.2,...all.map(p=>{const v=p.clone().sub(m0);return Math.max((Math.abs(v.dot(r))+.45)/tw,(Math.abs(v.dot(u))+.4)/th)+v.dot(d)})),at=m0.clone().addScaledVector(d,need);
      ray.set(at,d.clone().negate());ray.far=need;const hid=ray.intersectObjects(solid.filter(q=>q.visible&&!q.userData.wall),false).length;if(!best||hid*3+need<best.cost)best={cost:hid*3+need,at}}
    o.position.copy(best.at);o.lookAt(m0);o.updateMatrixWorld(true);
    const off=new Set();for(const p of[m0,...seen]){const v=p.clone().sub(best.at),d=v.length();ray.set(best.at,v.normalize());ray.far=d*.96;for(const h of ray.intersectObjects(solid,false))if(h.object.userData.wall)off.add(h.object)}
    film.look=k=>{const[P]=aim(k);rig.position.copy(P);rig.quaternion.copy(c.quaternion);const was=[...off].map(q=>q.visible);off.forEach(q=>{q.visible=false});R.render(S,o);[...off].forEach((q,i)=>{q.visible=was[i]})};
    const on=all.map(p=>p.clone().project(o));return[[1,-1],[-1,-1],[1,1],[-1,1]].map(([x,y])=>({corner:[x,y],busy:on.reduce((n,p)=>n+Math.max(0,1-Math.max(Math.abs(p.x-x)/.85,Math.abs(p.y-y)/.85)),0)})).sort((a,b)=>a.busy-b.busy)[0].corner};
  // Bodies inside things, measured: every point of everybody and of the product against every block, through the whole shot. {who, thing, deep, k, push: the shortest way out,
  // [x, z] in metres}. Three points of a body were asked before, and a chair back went through a chest between them: the video model films what the plan shows (12-28)
  const clips=film.clips=()=>{const worst=new Map(),p=new T.Vector3(),ground=o=>{const b=new T.Box3().setFromObject(o),s=b.getSize(new T.Vector3());return b.max.y<.3&&Math.min(s.x,s.z)>1||b.max.y<.05},visible=solid.filter(o=>o.visible&&!o.userData.exact&&!o.userData.wall&&o.userData.thing!=="far wall of the room"&&!ground(o)),goods=solid.filter(o=>o.visible&&o.userData.exact);
    // along every edge of a body too: a smooth arm has points at its ends only, and a chair back went between them
    const skin=g=>g.userData.skin??=(()=>{const v=g.attributes.position,ix=g.index,n=ix?ix.count:v.count,at=[],a=new T.Vector3(),b=new T.Vector3(),step=3*Math.max(1,n/3/900|0);
      for(let t=0;t+2<n;t+=step)for(const[i,j]of[[0,1],[1,2],[2,0]]){a.fromBufferAttribute(v,ix?ix.getX(t+i):t+i);b.fromBufferAttribute(v,ix?ix.getX(t+j):t+j);const m=Math.max(1,Math.ceil(a.distanceTo(b)/.02));for(let q=0;q<m;q++)at.push(a.clone().lerp(b,q/m))}return at})();
    const points=o=>{const all=[];o.traverse(m=>{if(m.geometry)for(const v of skin(m.geometry))all.push(v.clone().applyMatrix4(m.matrixWorld))});return all};
    // [from, to]: how far below its top a block counts. A cushion gives way, legs go under a table
    // out: how far the whole body has to go to each side to be clear of the block, not only the part inside it
    const into=(name,all,o,k,[from,to]=[.03,99])=>{const g=o.geometry.parameters,round=g.radiusTop,hw=round||g.width/2,hd=round||g.depth/2,h=g.height,out=[0,0,0,0],thin=Math.min(.02,hw*.6,hd*.6);let inside=false;
      for(const w of all){p.copy(w);o.worldToLocal(p);if(p.y>h/2-from||p.y<h/2-to||p.y<-h/2+.01)continue;const x=hw-Math.abs(p.x),z=hd-Math.abs(p.z);if(x<=0&&z<=0)continue;
        if(z>0){out[0]=Math.max(out[0],hw-p.x);out[1]=Math.max(out[1],hw+p.x)}if(x>0){out[2]=Math.max(out[2],hd-p.z);out[3]=Math.max(out[3],hd+p.z)}
        if(Math.min(x,z)>=thin&&(!round||round-Math.hypot(p.x,p.z)>=.02))inside=true}
      const deep=Math.min(...out),i=out.indexOf(deep),key=name+o.uuid;if(!inside||deep<.03||worst.get(key)?.deep>=deep)return;
      const way=[[1,0],[-1,0],[0,1],[0,-1]][i],v=new T.Vector3(way[0],0,way[1]).applyQuaternion(o.quaternion);worst.set(key,{who:name,thing:o.userData.thing,block:blocks.indexOf(o),deep:+deep.toFixed(3),k:+k.toFixed(2),push:[+(v.x*(deep+.02)).toFixed(3),+(v.z*(deep+.02)).toFixed(3)]})};
    for(let i=0;i<=8;i++){const k=i/8;place(k);folk.forEach((g,j)=>{const all=points(g),sits=g.userData.sits;for(const o of visible){const table=/\b(table|desk|counter|bar)$/i.test(o.userData.thing);into(marks[j].who,all,o,k,sits?table?[.03,.18]:[.16,99]:undefined)}
        for(const o of goods){const b=new T.Box3().setFromObject(o),s=b.getSize(new T.Vector3()),m=b.getCenter(new T.Vector3());let far=0,v=null;for(const w of all){const r=1-Math.hypot((w.x-m.x)/s.x*2,(w.y-m.y)/s.y*2,(w.z-m.z)/s.z*2);if(r>far){far=r;v=w}}
          const deep=far*Math.min(s.x,s.z)/2,key=marks[j].who+o.uuid;if(deep>.03&&!(worst.get(key)?.deep>=deep)){const d=new T.Vector3(g.position.x-m.x,0,g.position.z-m.z).normalize();worst.set(key,{who:marks[j].who,thing:o.userData.thing,block:blocks.indexOf(o),deep:+deep.toFixed(3),k,push:[+(d.x*(deep+.03)).toFixed(3),+(d.z*(deep+.03)).toFixed(3)]})}}})}
    for(const o of goods){const all=points(o);for(const q of visible)into(o.userData.thing,all,q,0)}
    place(0);return[...worst.values()].sort((a,b)=>b.deep-a.deep)};
  // Is every moment right, not only the first? In words, for the crew: jumps and jerks of the camera or of somebody, bodies inside things, a head leaving the picture, nothing moving
  film.check=(fps=24)=>{const n=Math.max(8,Math.round(long*fps)),out=[],cam=[],turn=[],body=folk.map(()=>[]),boxes=solid.filter(o=>o.visible&&!o.userData.wall&&o.userData.thing!=="far wall of the room").map(o=>[o,new T.Box3().setFromObject(o).expandByScalar(-.05)]),through=new Map(),deep=clips(),lost=new Set(),cutoff=new Set(),in0=new Set();let inside=null;
    const say=(what,i)=>out.push(`${what} at ${(i/fps).toFixed(1)} s`),worst=(v,f)=>v.reduce((b,x,i)=>f(x)>b[0]?[f(x),i]:b,[0,0]);
    for(let i=0;i<=n;i++){const[P]=aim(i/n);c.updateMatrixWorld(true);cam.push(P.clone());turn.push(c.getWorldDirection(new T.Vector3()));
      for(const[o,b]of boxes)if(!inside&&b.containsPoint(P))inside=[o.userData.thing,i];
      folk.forEach((g,j)=>{const size=g.scale.y,e=eye(g);body[j].push([g.position.clone(),e.clone(),g.rotation.y,size]);
        if(main.includes(g)){q.copy(e).project(c);const seen=Math.abs(q.x)<1&&Math.abs(q.y)<1&&q.z<1;if(!i&&seen)in0.add(j);else if(!seen&&in0.has(j)&&!lost.has(j)){lost.add(j);say(`${marks[j].who}'s head leaves the picture`,i)}else if(seen&&first.includes(g)&&capped(g)&&!cutoff.has(j)){cutoff.add(j);say(`the top of ${marks[j].who}'s head is cut off`,i)}}})}
    if(!s.hands&&!thing&&s.size!=="extreme close-up"&&s.size!=="close-up")for(const g of main)if(!first.includes(g))out.push(`${marks[folk.indexOf(g)].who}'s head is cut off by the edge of the first picture`);
    const reach=main.length?Math.max(.5,cam[0].distanceTo(eye(main[0]))):2,step=cam.slice(1).map((p,i)=>p.clone().sub(cam[i])),jerk=worst(step.slice(1).map((v,i)=>v.distanceTo(step[i])/reach),x=>x),fast=worst(step.map(v=>v.length()/reach*fps),x=>x);
    if(jerk[0]>.009)say("the camera jerks",jerk[1]+1);if(fast[0]>2.2)say("the camera is too fast to follow",fast[1]);
    const deg=turn.slice(1).map((v,i)=>v.angleTo(turn[i])/rad),flick=worst(deg.slice(1).map((v,i)=>Math.abs(v-deg[i])),x=>x);if(flick[0]>.55)say("the camera's view snaps round",flick[1]+1);
    if(inside)say(`the camera goes through the ${inside[0]}`,inside[1]);
    let life=Math.max(...step.map(v=>v.length()/reach),0);
    body.forEach((v,j)=>{const size=v[0][3],go=v.slice(1).map((x,i)=>x[1].clone().sub(v[i][1]).divideScalar(size)),hit=worst(go.slice(1).map((x,i)=>x.distanceTo(go[i])),x=>x),spin=worst(v.slice(1).map((x,i)=>Math.abs(x[2]-v[i][2])/rad),x=>x);
      if(hit[0]>.075)say(`${marks[j].who} jerks`,hit[1]+1);if(spin[0]>16)say(`${marks[j].who} turns round in a flash`,spin[1]);life=Math.max(life,...go.map(x=>x.length()))});
    // somebody sunk into the floor where the camera sees it is filmed like that: a man without legs (12-27)
    for(const k of[0,1]){aim(k);c.updateMatrixWorld(true);folk.forEach((g,j)=>{const f=new T.Vector3(g.position.x,.02,g.position.z);if(through.has("floor"+j)||new T.Box3().setFromObject(g,true).min.y>-.08)return;
      const v=f.clone().sub(c.position),d=v.length();ray.set(c.position,v.normalize());ray.far=d*.97;q.copy(f).project(c);
      if(Math.abs(q.x)<1&&Math.abs(q.y)<1&&q.z<1&&!ray.intersectObjects(solid.filter(o=>o.visible),false).length)through.set("floor"+j,[marks[j].who,"body","floor",k*n])})}
    for(const[w,part,thing,i]of through.values())say(`${w}'s ${part} is inside the ${thing}`,i);
    for(const d of deep)out.push(`${d.who} is ${Math.round(d.deep*100)} cm inside the ${d.thing} at ${(d.k*long).toFixed(1)} s`);
    if(life<.0012)out.push("nothing moves in this shot");aim(0);return out};
  // the same picture as distances: near is white. From the nearest thing in the picture to the farthest, as the picture models learned it: over a fixed range
  // (a picture has 256 greys: depth(true) is what is lost between two of them, or the steps are drawn as planks on a wall and rings round a head)
  // somebody at the back had the grey of the wall behind them, and a second one was drawn somewhere else
  film.depth=(fine,range)=>{let near=1e9,far=0;const eye=new T.Raycaster(),to=new T.Vector3(),ahead=c.getWorldDirection(new T.Vector3()),all=[floor,...folk,...solid.filter(m=>m.visible),...(roof?[roof]:[])];eye.layers.enable(1);S.updateMatrixWorld(true);
    for(let i=0;i<=40;i++)for(let j=0;j<=24;j++){eye.setFromCamera(to.set(i/20-1,j/12-1,0),c);const h=eye.intersectObjects(all,true).find(h=>h.object.visible);if(!h||h.distance>40)continue;const z=h.point.sub(c.position).dot(ahead);near=Math.min(near,z);far=Math.max(far,z)}
    if(far<=near){near=.5;far=8}near=Math.max(.05,near*.97);far=far*1.12+.1;if(range)[near,far]=range;const bg=S.background,M=new T.ShaderMaterial({uniforms:{a:{value:near},b:{value:far},fine:{value:fine?1:0}},vertexShader:"varying float z;void main(){vec4 p=modelViewMatrix*vec4(position,1.);z=-p.z;gl_Position=projectionMatrix*p;}",
      fragmentShader:"varying float z;uniform float a,b,fine;void main(){float d=pow(clamp((1./z-1./b)/(1./a-1./b),0.,1.),.8)*255.;gl_FragColor=vec4(vec3(fine>.5?fract(d):floor(d)/255.),1.);}",side:T.DoubleSide});S.background=new T.Color(0);S.overrideMaterial=M;
    // the nose that shows a person where somebody looks is as long as a beak: here it is a nose
    const noses=folk.map(g=>g.userData.nose);noses.forEach(n=>{n.scale.setScalar(.45);n.position.z=.097});R.render(S,c);noses.forEach(n=>{n.scale.setScalar(1);n.position.z=.12});S.overrideMaterial=null;S.background=bg;return[near,far]};
  // the whole shot as distances, over one range: measured anew in every frame, the walls would breathe. Windows and curtains are left to the picture of
  // the place: drawn there on another wall, their plate was filmed too, as a cloth hanging behind somebody (12-27)
  film.deep=k=>{for(const o of solid)if(/\b(windows?|curtains?|blinds?)$/i.test(o.userData.thing||""))o.visible=false;if(!k){const r=[0,.5,1].map(k=>{film.frame(k);return film.depth()});film.range=[Math.min(...r.map(x=>x[0])),Math.max(...r.map(x=>x[1]))]}film.frame(k);film.depth(false,film.range)};
  // where the people (red) and the small things that stand on something (green) are in the first frame, and those things' boxes
  film.who=()=>{film.aim(0);const loose=solid.filter(o=>{const v=new T.Box3().setFromObject(o),z=v.getSize(new T.Vector3());return o.visible&&!o.userData.wall&&v.min.y>.05&&Math.max(z.x,z.y,z.z)<.6}),bg=S.background,kept=[],paint=(o,k)=>{kept.push([o,o.material]);o.material=new T.MeshBasicMaterial({color:k,side:T.DoubleSide})};
    for(const o of[...solid,floor,...(roof?[roof]:[])])paint(o,loose.includes(o)?0x00ff00:0);for(const g of folk)g.traverse(o=>{if(o.isMesh)paint(o,0xff0000)});S.background=new T.Color(0);R.render(S,c);S.background=bg;for(const[o,m]of kept)o.material=m;
    const by={};for(const o of loose){const v=new T.Box3().setFromObject(o),b=by[o.userData.thing]||(by[o.userData.thing]=[1,1,0,0]);for(let i=0;i<8;i++){const p=new T.Vector3(i&1?v.max.x:v.min.x,i&2?v.max.y:v.min.y,i&4?v.max.z:v.min.z).project(c);if(p.z>1)continue;const x=p.x/2+.5,y=.5-p.y/2;b[0]=Math.min(b[0],x);b[1]=Math.min(b[1],y);b[2]=Math.max(b[2],x);b[3]=Math.max(b[3],y)}}
    return Object.entries(by).map(([thing,b])=>({thing,box:b.map(v=>+Math.min(1,Math.max(0,v)).toFixed(4))})).filter(t=>t.box[2]-t.box[0]>.02&&t.box[3]-t.box[1]>.02)};
  // The finished still thrown onto the set from the first camera, and stuck to it: walls and people then move in the film's own colours. Every person and
  // every block wears its own cut-out, filled up from its own colours where that camera could not look, so nobody leaves a shadow on the wall and no stool
  // smears over the counter. clothe(picture) once, then frame(k)
  film.clothe=(img,room,cut)=>{frame(0);folk.forEach(g=>{const n=g.userData.nose;n.scale.setScalar(.45);n.position.z=.097});S.updateMatrixWorld(true);c.updateMatrixWorld(true);const owner=new Map(),things=[...solid.filter(o=>o.visible),floor,...(roof?[roof]:[])];folk.forEach((g,i)=>g.traverse(o=>{if(o.isMesh)owner.set(o,i)}));things.forEach((o,i)=>owner.set(o,folk.length+i));
    const VP=new T.Matrix4().multiplyMatrices(c.projectionMatrix,c.matrixWorldInverse),bg=S.background,Z=new T.WebGLRenderTarget(W,H),raw=new Uint8Array(W*H*4),kept=new Map();
    S.background=new T.Color(0);for(const[o,i]of owner){kept.set(o,o.material);o.material=new T.ShaderMaterial({uniforms:{i:{value:(i+1)/255}},vertexShader:"void main(){gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.);}",fragmentShader:"uniform float i;void main(){gl_FragColor=vec4(i,0.,0.,1.);}",side:T.DoubleSide})}
    R.setRenderTarget(Z);R.render(S,c);R.readRenderTargetPixels(Z,0,0,W,H,raw);R.setRenderTarget(null);S.background=bg;const whose=new Int16Array(W*H);for(let i=0;i<W*H;i++)whose[i]=raw[i*4]-1;
    const cv=document.createElement("canvas");cv.width=W;cv.height=H;const x2=cv.getContext("2d");x2.translate(0,H);x2.scale(1,-1);x2.drawImage(img,0,0,W,H);const art=x2.getImageData(0,0,W,H).data;
    // cut: the actors' own outline. A dummy's head is bigger than the head it wears, and carried a ring of wall along behind an ear
    let own=null;if(cut){x2.drawImage(cut,0,0,W,H);const m=x2.getImageData(0,0,W,H).data;own=new Uint8Array(W*H);for(let i=0;i<W*H;i++)own[i]=m[i*4]}      // bottom row first, like the textures
    const grow=(m,r)=>{for(const[step,n,len]of[[1,W,H],[W,H,W]])for(let j=0;j<len;j++){const at=step===1?j*W:j;let last=-1e9;const row=new Uint8Array(n);for(let i=0;i<n;i++){if(m[at+i*step])last=i;if(i-last<=r)row[i]=1}last=1e9;for(let i=n-1;i>=0;i--){if(m[at+i*step])last=i;if(last-i<=r)row[i]=1}for(let i=0;i<n;i++)m[at+i*step]=row[i]}return m};
    const fill=keep=>{let w=W,h=H,p=new Float32Array(w*h*4);const up=[];let sum=[0,0,0,0];for(let i=0;i<w*h;i++)if(keep[i]){for(let q=0;q<3;q++)sum[q]+=p[i*4+q]=art[i*4+q];p[i*4+3]=1;sum[3]++}
      while(Math.min(w,h)>2){up.push([p,w,h]);const W2=w>>1,H2=h>>1,n=new Float32Array(W2*H2*4);for(let y=0;y<H2;y++)for(let x=0;x<W2;x++){const to=(y*W2+x)*4;for(const at of[(2*y*w+2*x)*4,(2*y*w+2*x+1)*4,((2*y+1)*w+2*x)*4,((2*y+1)*w+2*x+1)*4])for(let q=0;q<4;q++)n[to+q]+=p[at+q];const k=n[to+3];if(k>1)for(let q=0;q<4;q++)n[to+q]/=k}p=n;w=W2;h=H2}
      for(let i=0;i<w*h;i++){const k=p[i*4+3];for(let q=0;q<3;q++)p[i*4+q]=k?p[i*4+q]/k:sum[q]/Math.max(1,sum[3])}
      while(up.length){const[f,W2,H2]=up.pop(),n=new Float32Array(W2*H2*4);for(let y=0;y<H2;y++)for(let x=0;x<W2;x++){const to=(y*W2+x)*4,k=Math.min(1,f[to+3]);if(k===1){for(let q=0;q<3;q++)n[to+q]=f[to+q];continue}
          const u=Math.min(w-1,Math.max(0,x/2-.25)),v=Math.min(h-1,Math.max(0,y/2-.25)),a=u|0,b=v|0,s=u-a,t=v-b,a1=Math.min(w-1,a+1),b1=Math.min(h-1,b+1);for(let q=0;q<3;q++)n[to+q]=f[to+q]+(1-k)*((p[(b*w+a)*4+q]*(1-s)+p[(b*w+a1)*4+q]*s)*(1-t)+(p[(b1*w+a)*4+q]*(1-s)+p[(b1*w+a1)*4+q]*s)*t)}p=n;w=W2;h=H2}
      const d=new Uint8Array(W*H*4);for(let i=0;i<W*H*4;i++)d[i]=i%4===3?255:Math.min(255,Math.max(0,p[i]));const t=new T.DataTexture(d,W,H,T.RGBAFormat);t.minFilter=t.magFilter=T.LinearFilter;t.needsUpdate=true;return t};
    // a drawn person is wider than a dummy, with hair and sleeves: the set keeps clear of them, and the dummies grow a little to carry the hair along
    const near=Math.round(H*.014),people=grow(Uint8Array.from(whose,v=>v>=0&&v<folk.length),near*4),layer=[];if(own){const a=grow(Uint8Array.from(own,(v,j)=>v>40&&people[j]?1:0),3);people.set(a)}
    for(let i=0;i<folk.length+things.length;i++){let m=Uint8Array.from(whose,v=>v===i);if(i<folk.length){m=grow(m,near*2);for(let j=0;j<m.length;j++)if(whose[j]>=0&&whose[j]<folk.length&&whose[j]!==i||own&&own[j]<200)m[j]=0}
      else{// for the empty room, a little clear of what stands on it: a drawn thing is bigger than its block, and a red bear left half the table pink
        const rest=grow(Uint8Array.from(m,v=>!v),room&&m.reduce((a,b)=>a+b,0)>W*H*.02?near>>1:2);for(let j=0;j<m.length;j++)m[j]=rest[j]||people[j]?0:1}
      layer.push(m.reduce((a,b)=>a+b,0)>30?fill(m):null)}
    const place=fill(Uint8Array.from(people,v=>!v)),v=new T.Vector4(),line=new Uint8Array(W*H*4);if(own)for(let i=0;i<W*H;i++)line[i*4]=own[i];
    const edge=own?new T.DataTexture(line,W,H,T.RGBAFormat):place;edge.minFilter=edge.magFilter=T.LinearFilter;edge.needsUpdate=true;
    for(const[o,i]of owner){const man=i<folk.length;o.geometry=o.geometry.clone();const p=o.geometry.attributes.position,N=o.geometry.attributes.normal;if(man)for(let j=0;j<p.count;j++)p.setXYZ(j,p.getX(j)+N.getX(j)*.022,p.getY(j)+N.getY(j)*.022,p.getZ(j)+N.getZ(j)*.022);
      const at=new Float32Array(p.count*4),X=new T.Matrix4().multiplyMatrices(VP,o.matrixWorld);for(let j=0;j<p.count;j++){v.set(p.getX(j),p.getY(j),p.getZ(j),1).applyMatrix4(X);at.set([v.x,v.y,v.z,v.w],j*4)}o.geometry.setAttribute("at0",new T.BufferAttribute(at,4));o.castShadow=false;
      o.material=new T.ShaderMaterial({uniforms:{t:{value:layer[i]||place},edge:{value:edge},cut:{value:man&&own?1:0}},side:T.DoubleSide,vertexShader:"attribute vec4 at0;varying vec4 a;void main(){a=at0;gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.);}",
        fragmentShader:"varying vec4 a;uniform sampler2D t,edge;uniform float cut;void main(){vec2 u=clamp(a.xy/max(a.w,.01)*.5+.5,.002,.998);if(cut>.5&&texture2D(edge,u).r<.45)discard;gl_FragColor=texture2D(t,u);}"})}
    const e=place.image.data,far=[0,1,2].map(q=>{let s=0;for(let j=q;j<e.length;j+=4)s+=e[j];return s/(e.length/4)/255});S.background=new T.Color().setRGB(...far,T.SRGBColorSpace)};
  // what a camera placed by hand should be called, for the models that only read words
  const called=(P,A)=>{const at=main.length?mid:A,d=P.distanceTo(at),near=Object.entries(TALL).map(([k,v])=>[k,Math.abs(Math.log(2*d*half/v))]).sort((a,b)=>a[1]-b[1])[0][0],
    up=Math.asin((P.y-at.y)/d)/rad,round=Math.abs((Math.atan2(P.x-at.x,P.z-at.z)/rad-look+900)%360-180);
    return{size:near,angle:up>60?"overhead":up>18?"high angle":up<-14?"low angle":shoulder&&round<60?s.angle:round>135?"from behind":round>60&&!opposite?"side view":"eye level"}};
  const dispose=()=>{S.traverse(o=>{o.geometry?.dispose();o.material?.dispose?.()});L.dispose()};
  Object.assign(film,{S,c,blocks,folk,far:solid.find(o=>o.userData.thing==="far wall of the room"),mid,aim,move,path,trail,machine,called,dispose});
  // what the shot speaks of and the camera doesn't see, for a camera placed by hand too
  const gone=named.filter(m=>!view.things.some(t=>t.thing===m.userData.thing)).map(m=>m.userData.thing);
  film.said={gone,view,camera:{at:c.position.toArray().map(v=>+v.toFixed(3)),lens:Math.round(c.getFocalLength())},off:best.off,bad:+best.bad.toFixed(2),people:folk.map((g,i)=>{const e=eye(g).project(c),f=g.position.clone().project(c),to=c.position.clone().sub(eye(g)),away=to.length(),dir=new T.Vector3(Math.sin(g.rotation.y),0,Math.cos(g.rotation.y));to.setY(0).normalize();
      const turn=Math.acos(Math.min(1,Math.max(-1,dir.dot(to))))/rad,rightOf=new T.Vector3().crossVectors(new T.Vector3(0,1,0),to).dot(dir);
      return{sees:turn<15?"front":turn<72?(rightOf>0?"three-quarter right":"three-quarter left"):turn<122?(rightOf>0?"right":"left"):"back",away:+away.toFixed(2),head:+(()=>{const k=g.scale.y,a=g.localToWorld(new T.Vector3(0,g.userData.eye/k+.13*g.userData.head,.02)).project(c),b=g.localToWorld(new T.Vector3(0,g.userData.eye/k-.13*g.userData.head,.02)).project(c);return Math.hypot((a.x-b.x)*AR,a.y-b.y)/2})().toFixed(3),pose:marks[i].pose,who:marks[i].who,colour:COLOURS[Math.max(0,b.cast.findIndex(c=>c.id===marks[i].who))%4][0],x:+((e.x+1)/2).toFixed(3),y:+((1-e.y)/2).toFixed(3),in:Math.abs(e.x)<1&&Math.abs(e.y)<1&&e.z<1}})};
  return film};
