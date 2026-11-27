/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
/* Voxel arena theme: the site-wide 3D world behind every page (raw WebGL2 with a WebGL1 fallback, no dependencies),
   plus the small page behaviours of the visual layer: countdown, number count-up, reveal on scroll.
   The world map, camera keys and shader come from the approved mockup (templates/mockups/voxel.html).
   Engine v2: frame-rate independent motion (clamped dt + exponential smoothing), cubic camera flights between the
   eight cameras, zero allocations inside the render loop, DPR caps + adaptive resolution, pause when the home
   visor leaves the screen or the tab is hidden. */
(()=>{'use strict';
const D=document,root=D.documentElement;
const RM=matchMedia('(prefers-reduced-motion: reduce)').matches;
const MOB=matchMedia('(max-width:820px),(pointer:coarse)').matches;
const FINE=matchMedia('(pointer:fine)').matches&&!RM;
const LITE=!!(navigator.connection&&navigator.connection.saveData);
const GLYPH=['11111011111011111','10001010001010001','10000010001010000','10000010001010000','10000010101010000','10001010011010001','11111011111011111'];
const KEYS={
home:{p:[-10,7,9],t:[-14,3.2,41],pp:[-18,6,4],pt:[-1,-3.5,41]},
format:{p:[4,12,58],t:[0,9,90],pp:[7.5,13.3,58],pt:[-2,9,88]},
bracket:{p:[0,36,97],t:[0,0,113],pp:[0,46,99],pt:[0,0,113]},
teams:{p:[0,8,128],t:[0,7,150]},
cabinet:{p:[-9,11,160],t:[1,3,173]},
match:{p:[0,8,177],t:[0,11,197],pp:[-15,13,174],pt:[1,11,197]},
shop:{p:[0,7,215],t:[0,7,234]},
admin:{p:[18,44,170],t:[0,0,205],pp:[6,56,172],pt:[0,0,203]}};
const NAMES={home:'Арена',format:'Лестница',bracket:'Доска',teams:'Колонны',cabinet:'Состав',match:'Башни',shop:'Хранилище',admin:'Обзор'};
const ORDER=Object.keys(NAMES);
/* How far the camera travels forward while the page scrolls from top to bottom (inner pages). */
const TRAVEL={format:8,bracket:10,teams:12,cabinet:5,match:6,shop:10,admin:12};
const scene=KEYS[root.dataset.scene]?root.dataset.scene:'cabinet';
const HOME=scene==='home';
const visor=HOME?D.querySelector('[data-vx-visor]'):null;
const camUI=HOME?D.querySelector('[data-vx-cam]'):null;

/* ---------- allocation-free vector math (everything the loop touches is preallocated) ---------- */
const V3=()=>new Float32Array(3);
const camP=V3(),camT=V3(),goalP=V3(),goalT=V3(),keyP=V3(),keyT=V3(),fromP=V3(),fromT=V3(),F=V3(),R=V3(),U=V3(),outP=V3(),outT=V3(),CF=V3();
const ss=x=>x*x*(3-2*x);
const clamp01=x=>x<0?0:x>1?1:x;
const easeIO=x=>x<.5?4*x*x*x:1-(-2*x+2)*(-2*x+2)*(-2*x+2)/2;
const ease=(rate,dt)=>1-Math.exp(-rate*dt);
function copy3(o,a){o[0]=a[0];o[1]=a[1];o[2]=a[2]}
function lerp3(o,a,b,f){o[0]=a[0]+(b[0]-a[0])*f;o[1]=a[1]+(b[1]-a[1])*f;o[2]=a[2]+(b[2]-a[2])*f}
/* camera basis into F (forward), R (right), U (up) */
function basis(p,t){F[0]=t[0]-p[0];F[1]=t[1]-p[1];F[2]=t[2]-p[2];let l=Math.hypot(F[0],F[1],F[2])||1;F[0]/=l;F[1]/=l;F[2]/=l;
R[0]=F[2];R[1]=0;R[2]=-F[0];l=Math.hypot(R[0],R[2])||1;R[0]/=l;R[2]/=l;
U[0]=F[1]*R[2]-F[2]*R[1];U[1]=F[2]*R[0]-F[0]*R[2];U[2]=F[0]*R[1]-F[1]*R[0]}
let PORT=innerHeight>innerWidth*1.05;
function keyInto(id,p,t){const K=KEYS[id],pp=PORT&&K.pp;copy3(p,pp?K.pp:K.p);copy3(t,pp?K.pt:K.t)}

/* ---------- input ---------- */
let mx=0,my=0,smx=0,smy=0,hot=0,pulseT=-1e9;
if(FINE)addEventListener('pointermove',e=>{mx=e.clientX/innerWidth*2-1;my=e.clientY/innerHeight*2-1},{passive:true});
/* Team cards light their column in the world. */
if(scene==='teams')[...D.querySelectorAll('.team-card')].slice(0,8).forEach((c,i)=>{const on=()=>{hot=i+1},off=()=>{if(hot===i+1)hot=0};
c.addEventListener('pointerenter',on);c.addEventListener('pointerleave',off);c.addEventListener('focusin',on);c.addEventListener('focusout',off)});

/* ---------- world data ---------- */
function buildWorld(){const D=new Uint8Array(64*256*4);
const rnd=(x,z)=>{const s=Math.sin(x*127.1+z*311.7)*43758.5453;return s-Math.floor(s)};
const set=(x,z,h,m,amp,a)=>{if(x<-32||x>31||z<0||z>255)return;const i=(z*64+x+32)*4;D[i]=Math.min(255,Math.round(h*4));D[i+1]=m;D[i+2]=amp;D[i+3]=a||0};
const box=(x0,x1,z0,z1,h,m,amp,a)=>{for(let z=z0;z<=z1;z++)for(let x=x0;x<=x1;x++)set(x,z,h,m,amp,a)};
for(let z=0;z<256;z++)for(let x=-32;x<32;x++){const ax=Math.abs(x+.5);let h=1+rnd(x,z)*.8,m=rnd(x+9,z+3)>.88?1:0,amp=34;
if(ax>24){h=2+(ax-24)*2.1+rnd(x,z)*2.2;amp=8}set(x,z,h,m,amp)}
/* arena */
for(let z=8;z<60;z++)for(let x=-24;x<24;x++){const r=Math.hypot(x+.5,(z-41)*.9);set(x,z,1+(r>20?(r-20)*.35:0),rnd(x,z)>.86?1:0,r<8?6:22)}
box(-19,18,38,44,2,1,0);
for(let i=0;i<8;i++)box(-15+i*4,-14+i*4,30,31,i<4?5:3.5,3,0,i+1);
/* format stairs */
for(let k=0;k<5;k++){box(-13,-8,64+k*5,67+k*5,3+k*2.5,1,0);box(7,12,64+k*5,67+k*5,3+k*2.5,4,0)}
box(-3,2,88,91,17,2,0);box(-5,4,86,93,2.5,1,0);box(-3,2,88,91,17,2,0);
/* board */
box(-22,21,95,131,3,0,0);
let xs=[-18,-13,-8,-3,2,7,12,17],z0=100;xs.forEach((x,i)=>box(x,x+1,z0,z0+1,5,3,0,i+1));
for(let lv=0;lv<3;lv++){const nx=[];for(let i=0;i<xs.length;i+=2){const a=xs[i],b=xs[i+1],md=Math.round((a+b)/2);
for(let z=z0+2;z<=z0+4;z++){set(a,z,3.4,2,0);set(b+(lv?0:0),z,3.4,2,0)}for(let x=a;x<=b;x++)set(x,z0+5,3.4,2,0);set(md,z0+6,3.4,2,0);set(md,z0+7,3.4,2,0);
box(md,md+1,z0+8,z0+9,5.5+lv*1.2,lv===2?2:1,0);nx.push(md)}xs=nx;z0+=8}
/* team pillars */
for(let i=0;i<8;i++){const l=i%2===0,z=136+Math.floor(i/2)*6,x=l?-9:6;box(x-1,x+3,z-1,z+3,2.2,1,0);box(x,x+2,z,z+2,6+(i*37%5),3,0,i+1)}
/* cabinet roster */
box(-12,11,167,179,2,0,0);for(let i=0;i<5;i++)box(-10+i*4,-9+i*4,172,173,i<4?5:2.6,i<2?2:i===2?4:i===3?1:0,0);box(-2,-1,176,177,3.5,1,0);
/* towers */
for(let s=0;s<2;s++){const x0=s?4:-8,m=s?8:7;box(x0-1,x0+4,193,200,3,1,0);box(x0,x0+3,194,199,22,m,0);
[[x0,194],[x0+3,194],[x0,199],[x0+3,199]].forEach(c=>set(c[0],c[1],24,m,0));box(x0+1,x0+2,196,197,26,m,0)}
for(let z=186;z<210;z++)set(-1,z,1.6,1,0),set(0,z,1.6,1,0);
/* vault */
for(let z=214;z<248;z++)for(let x=-32;x<32;x++){const ax=Math.abs(x+.5),r=rnd(x*3,z*5);
if(ax>13||z>243)set(x,z,18+r*5+(z>243?5:0),r>.62?5:0,0);
else{const g=r<.13&&!(ax<5&&z<233)?3+Math.floor(rnd(x+5,z+11)*9):0;
if(r>.93&&ax>3)set(x,z,2+rnd(x,z+2)*5,5,0);else set(x,z,1,6,0,g)}}
return D}

/* ---------- shader ---------- */
const VS='attribute vec2 a;void main(){gl_Position=vec4(a,0.,1.);}';
const worldFS=(steps,shadow)=>`
#ifdef GL_FRAGMENT_PRECISION_HIGH
precision highp float;
#else
precision mediump float;
#endif
#define STEPS ${steps}
${shadow?'#define SHADOW':''}
uniform sampler2D uW,uL;uniform vec2 uRes;uniform float uT,uHot,uHotA,uPulse,uIntro,uPx,uFade;
uniform vec3 uP,uCR,uCU,uCF;
const vec3 LIME=vec3(.72,.93,.40),AMB=vec3(.92,.74,.42),ICE=vec3(.56,.86,.93),FOG=vec3(.010,.025,.018);
float T,K,H;vec3 N,C;vec4 S;
float hash(vec2 p){return fract(sin(dot(p,vec2(127.1,311.7)))*43758.5453);}
vec4 cell(vec2 c){return texture2D(uW,(c+vec2(32.5,.5))/vec2(64.,256.));}
float hgt(vec4 s,vec2 c){float h=s.r*63.75;
float w=sin(c.x*.31+uT*.7)+sin(c.y*.23-uT*.55)+sin((c.x+c.y)*.13+uT*.35);
h+=s.b*8.*(w*.1667+.5);
if(floor(s.g*255.+.5)==3.&&abs(s.a*255.-uHot)<.5)h+=2.5*uHotA;return h;}
bool letter(vec3 c){if(c.z<40.||c.z>42.||abs(c.x+.5)>17.||c.y<2.||c.y>1.+14.*uIntro)return false;
vec2 px=vec2(floor((c.x+17.)*.5),6.-floor((c.y-2.)*.5));return texture2D(uL,(px+.5)/vec2(32.,8.)).r>.5;}
bool trace(vec3 ro,vec3 rd){vec3 c=floor(ro),ri=1./rd,st=sign(rd),sd=(c-ro+.5+st*.5)*ri,mk=vec3(0.);float t=0.;
for(int i=0;i<STEPS;i++){vec4 s=cell(c.xz);float h=hgt(s,c.xz);float tn=min(sd.x,min(sd.y,sd.z));
bool hit=false;vec3 n=-mk*st;float th=t,k=0.;
if(c.y<h){if(c.y+1.<=h)hit=true;else{float ye=ro.y+rd.y*t;if(ye<=h)hit=true;else if(rd.y<0.){float tp=(h-ro.y)*ri.y;if(tp<=tn){hit=true;th=tp;n=vec3(0.,1.,0.);}}}}
if(!hit){if(floor(s.g*255.+.5)==6.&&s.a>0.&&c.y==floor(s.a*255.+.5)){hit=true;k=2.;}else if(letter(c)){hit=true;k=1.;}}
if(hit&&i>0){T=th;N=n;C=c;S=s;H=h;K=k;return true;}
mk=step(sd.xyz,sd.yzx)*step(sd.xyz,sd.zxy);t=tn;sd+=mk*st*ri;c+=mk*st;
if(t>150.||(c.y>34.&&rd.y>0.))break;}
T=t;return false;}
#ifdef SHADOW
float shadow(vec3 ro,vec3 rd){vec3 c=floor(ro),ri=1./rd,st=sign(rd),sd=(c-ro+.5+st*.5)*ri,mk;float t=0.;
for(int i=0;i<26;i++){float tn=min(sd.x,min(sd.y,sd.z));vec4 s=cell(c.xz);
if(i>0&&(ro.y+rd.y*(t+tn)*.5<hgt(s,c.xz)||letter(c)))return .5;
mk=step(sd.xyz,sd.yzx)*step(sd.xyz,sd.zxy);t=tn;sd+=mk*st*ri;c+=mk*st;if(c.y>30.)break;}return 1.;}
#endif
vec3 sky(vec3 rd){float hz=exp(-abs(rd.y)*4.5);vec3 c=mix(vec3(.006,.011,.009),FOG*1.9,hz);
if(rd.y>.03){vec2 g=floor(rd.xz/(rd.y+.25)*150.);float h=hash(g);c+=step(.997,h)*vec3(.4,.55,.42)*(.6+.4*sin(uT*1.3+h*900.))*smoothstep(.03,.3,rd.y);}
return c;}
vec3 shade(vec3 ro,vec3 rd,float dist){vec3 p=ro+rd*T,n=N;float m=floor(S.g*255.+.5),id=floor(S.a*255.+.5);
vec2 f;float side=0.;
if(n.y!=0.)f=fract(p.xz);else{float u=n.x!=0.?p.z:p.x;float v=K>0.?p.y:H-p.y;f=fract(vec2(u,v));if(K==0.)side=1.;}
float w=max(.022,dist*uPx*1.1);vec2 d=abs(f-.5);
vec2 e=smoothstep(.5-w,.5-w*.3,d);if(side>0.)e.y*=(H-p.y<.5)?1.:.35;
float line=max(e.x,e.y)*min(1.,.035/w+.12);
vec2 e2=smoothstep(w,0.,abs(d-.36));float inl=max(e2.x*step(d.y,.36),e2.y*step(d.x,.36))*min(1.,.03/w);
vec3 alb=vec3(.03,.04,.034),ec=LIME,emc=LIME;float ei=.045,em=0.,ii=0.;
if(m==1.){ei=.2;}
else if(m==2.){ei=.5;em=.05+(n.y>0.?.16:0.);ii=.1;}
else if(m==3.){float ht=abs(id-uHot)<.5?uHotA:0.;float lit=step(id,4.5);ei=.14+lit*.3+ht*1.;em=lit*.015+ht*.2+(n.y>0.?lit*.22:0.);ii=ht*.3;}
else if(m==4.){ec=AMB;emc=AMB;ei=.4;em=.035+.02*sin(uT*1.6+p.z*.3);}
else if(m==5.){ec=ICE;emc=ICE;ei=.5;em=.1+.08*sin(uT+hash(C.xz)*40.);alb=vec3(.02,.05,.06);ii=.15;}
else if(m==6.){ec=ICE;ei=.14;}
else if(m==7.||m==8.){if(m==8.){ec=vec3(.8,.88,.9);emc=ec;}ei=.4;em=.02;
if(n.y==0.){vec2 g=floor(vec2(n.x!=0.?p.z:p.x,p.y));float hs=hash(g+m);float win=step(.55,hs)*step(d.x,.2)*step(d.y,.28);em+=win*(.35+.25*sin(uT*.9+hs*40.));}}
if(K==1.){alb=vec3(.035,.05,.03);ec=LIME;emc=LIME;ei=.75;em=.022+.05*smoothstep(12.,2.,p.y);ii=.1;}
if(K==2.){float g=hash(C.xz+C.y*7.);ec=g<.55?ICE:(g<.8?vec3(.85,.95,.95):LIME);emc=ec;alb=ec*.1;ei=.7;em=.3+.16*sin(uT*1.4+g*40.);ii=.0;}
float ao=1.;
if(n.y>0.&&K==0.){vec2 q=C.xz;float a=0.;
a+=clamp(hgt(cell(q+vec2(1.,0.)),q+vec2(1.,0.))-H,0.,2.)*f.x*f.x;a+=clamp(hgt(cell(q-vec2(1.,0.)),q-vec2(1.,0.))-H,0.,2.)*(1.-f.x)*(1.-f.x);
a+=clamp(hgt(cell(q+vec2(0.,1.)),q+vec2(0.,1.))-H,0.,2.)*f.y*f.y;a+=clamp(hgt(cell(q-vec2(0.,1.)),q-vec2(0.,1.))-H,0.,2.)*(1.-f.y)*(1.-f.y);ao=1.-min(a*.4,.8);}
else if(n.y==0.){vec2 q=C.xz+n.xz;float g=hgt(cell(q),q);ao=.35+.65*smoothstep(0.,3.,p.y-g);}
float fs=n.y>0.?1.:(n.x!=0.?.55:.32);float sh=1.;
#ifdef SHADOW
vec3 L=normalize(vec3(-.45,.8,-.35));if(dot(n,L)>0.)sh=shadow(p+n*.02,L);
#endif
vec3 col=alb*fs*ao*sh*vec3(.9,1.05,1.);
vec3 ld=vec3(clamp(p.x,-17.,17.),8.,39.5)-p;float d2=dot(ld,ld);
col+=alb*LIME*uIntro*max(dot(n,normalize(ld)),0.)*ao*36./(10.+d2);
col+=emc*em*(.6+.4*ao);col+=ec*(ei*line+ii*inl)*(.5+.5*ao);
float rr=length(p.xz-vec2(0.,41.));float ring=exp(-abs(rr-uPulse)*.9)*step(p.z,62.)*clamp(1.-uPulse/44.,0.,1.);
col+=LIME*ring*(.5*line+.03);
return col;}
void main(){const vec3 OBS=vec3(.0275,.0392,.0314);if(uFade>.995){gl_FragColor=vec4(OBS,1.);return;}vec2 uv=(gl_FragCoord.xy*2.-uRes)/uRes.y;
vec3 rd=normalize(uCR*uv.x+uCU*uv.y+uCF+vec3(1.3e-4,1.7e-4,1.1e-4));vec3 ro=uP;float t0=0.;
if(ro.y>34.&&rd.y<0.){t0=(33.99-ro.y)/rd.y;ro+=rd*t0;}
vec3 col;float dist=160.;
if(ro.y<=34.&&trace(ro,rd)){dist=T+t0;col=shade(ro,rd,dist);float fg=1.-exp(-dist*.0115);col=mix(col,FOG*(1.+.8*exp(-abs(rd.y)*4.)),fg);}
else col=sky(rd);
vec3 lc=vec3(0.,9.,41.)-uP;float tl=dot(lc,rd);if(tl>0.){float dd=length(lc-rd*min(tl,dist));col+=LIME*uIntro*.016/(1.+dd*dd*.02)*smoothstep(0.,6.,min(tl,dist));}
col=col/(1.+col*.6);col=pow(col,vec3(.4545));
col*=1.-.28*dot(uv*.5,uv*.5);col+=(hash(gl_FragCoord.xy+fract(uT)*61.)-.5)/90.;
gl_FragColor=vec4(mix(col,OBS,uFade),1.);}`;

function prog(gl,fs){const mk=(t,s)=>{const o=gl.createShader(t);gl.shaderSource(o,s);gl.compileShader(o);if(!gl.getShaderParameter(o,gl.COMPILE_STATUS))throw new Error(gl.getShaderInfoLog(o));return o};
const p=gl.createProgram();gl.attachShader(p,mk(gl.VERTEX_SHADER,VS));gl.attachShader(p,mk(gl.FRAGMENT_SHADER,fs));gl.bindAttribLocation(p,0,'a');gl.linkProgram(p);
if(!gl.getProgramParameter(p,gl.LINK_STATUS))throw new Error(gl.getProgramInfoLog(p));
const b=gl.createBuffer();gl.bindBuffer(gl.ARRAY_BUFFER,b);gl.bufferData(gl.ARRAY_BUFFER,new Float32Array([-1,-1,3,-1,-1,3]),gl.STATIC_DRAW);gl.enableVertexAttribArray(0);gl.vertexAttribPointer(0,2,gl.FLOAT,false,0,0);
const U={};['uW','uL','uRes','uT','uPx','uHot','uHotA','uIntro','uPulse','uP','uCR','uCU','uCF','uFade'].forEach(n=>{U[n]=gl.getUniformLocation(p,n)});return{p,U}}

/* ---------- world renderer ---------- */
let cv=null,gl=null,WP=null,GL2=false,running=false,visible=true,raf=0;
const CTX={antialias:false,alpha:false,depth:false,stencil:false,powerPreference:'high-performance',preserveDrawingBuffer:false};
function makeCanvas(){const c=D.createElement('canvas');c.className='vx-world';c.setAttribute('aria-hidden','true');return c}
function initWorld(){WP=prog(gl,worldFS(MOB?88:112,!MOB));gl.useProgram(WP.p);gl.disable(gl.DEPTH_TEST);gl.disable(gl.BLEND);
const tex=(unit,w,h,fmt,data)=>{const t=gl.createTexture();gl.activeTexture(gl.TEXTURE0+unit);gl.bindTexture(gl.TEXTURE_2D,t);gl.pixelStorei(gl.UNPACK_ALIGNMENT,1);
gl.texImage2D(gl.TEXTURE_2D,0,fmt,w,h,0,fmt,gl.UNSIGNED_BYTE,data);[gl.TEXTURE_MIN_FILTER,gl.TEXTURE_MAG_FILTER].forEach(f=>gl.texParameteri(gl.TEXTURE_2D,f,gl.NEAREST));[gl.TEXTURE_WRAP_S,gl.TEXTURE_WRAP_T].forEach(f=>gl.texParameteri(gl.TEXTURE_2D,f,gl.CLAMP_TO_EDGE))};
tex(0,64,256,gl.RGBA,buildWorld());
const LB=new Uint8Array(32*8);GLYPH.forEach((r,y)=>[...r].forEach((c,x)=>{if(c==='1')LB[y*32+x]=255}));tex(1,32,8,gl.LUMINANCE,LB);
gl.uniform1i(WP.U.uW,0);gl.uniform1i(WP.U.uL,1)}
/* Resolution: devicePixelRatio is capped (1.5 desktop, 1.25 phones); `dyn` is the adaptive scale (0.5..1). */
const CAP=MOB?1.25:1.5,BASE=MOB?1.25:1.5;
let cssW=innerWidth,cssH=innerHeight,dyn=1;
function sizeWorld(){const d=Math.min(devicePixelRatio||1,CAP)/BASE*dyn;const w=Math.max(2,Math.round(cssW*d)),h=Math.max(2,Math.round(cssH*d));
if(cv.width!==w||cv.height!==h){cv.width=w;cv.height=h}}
function drawWorld(p,t,time,hotA,intro,fade){const fl=PORT?.95:1.5;basis(p,t);CF[0]=F[0]*fl;CF[1]=F[1]*fl;CF[2]=F[2]*fl;const u=WP.U;
gl.viewport(0,0,cv.width,cv.height);
gl.uniform2f(u.uRes,cv.width,cv.height);gl.uniform1f(u.uT,time);gl.uniform1f(u.uPx,2/(cv.height*fl));
gl.uniform1f(u.uHot,hotId);gl.uniform1f(u.uHotA,hotA);gl.uniform1f(u.uIntro,intro);gl.uniform1f(u.uFade,fade);
gl.uniform1f(u.uPulse,Math.min(60,(performance.now()-pulseT)/1000*16));
gl.uniform3fv(u.uP,p);gl.uniform3fv(u.uCR,R);gl.uniform3fv(u.uCU,U);gl.uniform3fv(u.uCF,CF);
gl.drawArrays(gl.TRIANGLES,0,3);frames++}

/* ---------- camera ---------- */
/* Home: eight cameras, cubic in-out flights between them (arcing over the world), the scroll dollies the camera
   back into the obsidian fog. Inner pages: one camera that travels forward with the page scroll. */
let camIdx=HOME?0:Math.max(0,ORDER.indexOf(scene)),flying=false,flS=0,flD=1,flArc=0,haveCam=false;
let scrollP=0,docMax=1,visorH=1,fade=0;
function goal(dt,now){
if(HOME){keyInto(ORDER[camIdx],keyP,keyT);
 if(flying){const u=clamp01((now-flS)/flD),e=easeIO(u);lerp3(goalP,fromP,keyP,e);lerp3(goalT,fromT,keyT,ss(clamp01(u*1.12)));goalP[1]+=Math.sin(Math.PI*e)*flArc;if(u>=1)flying=false}
 else{copy3(goalP,keyP);copy3(goalT,keyT)}
 const sp=clamp01(scrollY/visorH);scrollP=RM?sp:scrollP+(sp-scrollP)*ease(9,dt);
 basis(goalP,goalT);const back=scrollP*7.5;
 goalP[0]-=F[0]*back;goalP[1]+=scrollP*2.6-F[1]*back;goalP[2]-=F[2]*back;goalT[1]-=scrollP*1.4;
 fade=RM?0:ss(clamp01((scrollP-.3)/.62))}
else{keyInto(scene,goalP,goalT);const dz=clamp01(scrollY/docMax)*(TRAVEL[scene]||6);goalP[2]+=dz;goalT[2]+=dz}}
function flyTo(i){camIdx=(i+ORDER.length)%ORDER.length;
if(RM||!haveCam){haveCam=false;flying=false}else{copy3(fromP,camP);copy3(fromT,camT);keyInto(ORDER[camIdx],keyP,keyT);
 const dist=Math.hypot(keyP[0]-fromP[0],keyP[1]-fromP[1],keyP[2]-fromP[2]);flD=Math.min(3200,Math.max(1500,1300+dist*14));flArc=Math.min(14,1.5+dist*.085);flS=performance.now();flying=true}
labelHud();wake()}

/* ---------- loop ---------- */
/* Phones draw at a steady ~30 fps; the loop sleeps while the visitor types or leaves the page alone,
   so a form left open does not keep the GPU busy. Any scroll, touch or key wakes it. */
const GAP=MOB?28:0,IDLE=MOB?20000:45000,SLOW=MOB?46:22,FAST=MOB?36:17.5;
let hud=null,hudLabel=null,hotId=0,hotA=0,last=0,drawn=0,clock=RM?12:0,ema=0,lastAdj=0,t0=performance.now(),hudT=0,active=t0,typing=false,shown=false,frames=0,lastMeta='',fogged=false;
function frame(now){raf=0;if(!running||!visible)return;
if(GAP&&now-drawn<GAP-2){raf=requestAnimationFrame(frame);return}
const real=last?now-last:16.7;last=now;drawn=now;const dt=Math.min(.05,real/1000);
goal(dt,now);
if(!haveCam||RM){copy3(camP,goalP);copy3(camT,goalT);haveCam=true}
else{const k=ease(flying?14:HOME?7:3.2,dt);lerp3(camP,camP,goalP,k);lerp3(camT,camT,goalT,k)}
if(FINE){const k=ease(2.2,dt);smx+=(mx-smx)*k;smy+=(my-smy)*k}
if(!RM)clock+=dt*.55;
basis(camP,camT);
const sw=RM?0:Math.sin(clock*.45)*.25,bob=RM?0:Math.sin(clock*.37+1.3)*.07,ox=smx*.9+sw,oy=-smy*.6+bob;
outP[0]=camP[0]+R[0]*ox;outP[1]=camP[1]+oy;outP[2]=camP[2]+R[2]*ox;
outT[0]=camT[0]-R[0]*ox*2.2;outT[1]=camT[1]-oy*1.5;outT[2]=camT[2]-R[2]*ox*2.2;
if(hot)hotId=hot;if(RM)hotA=hot?1:0;else hotA+=((hot?1:0)-hotA)*ease(5,dt);
drawWorld(outP,outT,clock,hotA,RM||!HOME?1:ss(Math.min(1,(now-t0)/2600)),fade);
if(!shown){shown=true;cv.classList.add('on')}
if(now-hudT>250){hudT=now;metaHud()}
if(RM)return;
if(real<250){ema=ema?ema+(real-ema)*.06:real;
 if(now-t0>2000&&now-lastAdj>1500){if(ema>SLOW&&dyn>.5){dyn=Math.max(.5,dyn*.85);lastAdj=now;sizeWorld()}
 else if(ema<FAST&&dyn<1&&now-lastAdj>4000){dyn=Math.min(1,dyn/.85);lastAdj=now;sizeWorld()}}}
/* fully dissolved in fog (scrolled past the visor): nothing to draw until the scroll changes */
fogged=HOME&&!flying&&fade>.995&&Math.abs(clamp01(scrollY/visorH)-scrollP)<.002;
if(fogged||typing||(!flying&&now-active>IDLE))return;
raf=requestAnimationFrame(frame)}
function kick(){if(running&&visible&&!raf){last=0;fogged=false;raf=requestAnimationFrame(frame)}}
function wake(){active=performance.now();kick()}
/* telemetry */
const sgn=v=>(v<0?'−':'+')+String(Math.abs(Math.round(v))).padStart(3,'0');
function labelHud(){if(hudLabel)hudLabel.textContent='CAM 0'+(camIdx+1)+'/08 · '+NAMES[ORDER[camIdx]]}
function metaHud(){if(!hud)return;const id=HOME?ORDER[camIdx]:scene;
const txt=(HOME?'':'CAM 0'+(ORDER.indexOf(id)+1)+'/08 · '+NAMES[id]+' · ')+'X'+sgn(outP[0])+' Y'+sgn(outP[1])+' Z'+sgn(outP[2])+' · '+cv.width+'×'+cv.height;
if(txt!==lastMeta){lastMeta=txt;hud.textContent=txt}}

/* ---------- boot ---------- */
function start(){if(LITE)return false;
for(const kind of ['webgl2','webgl']){const c=makeCanvas();const g=c.getContext(kind,CTX);if(!g)continue;
 cv=c;gl=g;try{initWorld();GL2=kind==='webgl2';return true}catch(e){cv=null;gl=null}}
return false}
if(start()){
D.body.prepend(cv);root.dataset.vx=GL2?'webgl2':'webgl';
if(camUI){hud=camUI.querySelector('[data-vx-cam-meta]');hudLabel=camUI.querySelector('[data-vx-cam-label]');camUI.hidden=false;labelHud();
 camUI.addEventListener('click',e=>{const b=e.target.closest('[data-vx-cam-step]');if(b)flyTo(camIdx+(+b.dataset.vxCamStep||1))})}
else if(!MOB&&/^(teams|bracket|format)$/.test(scene)){hud=D.createElement('div');hud.className='vx-hud';hud.setAttribute('aria-hidden','true');D.body.append(hud)}
cv.addEventListener('webglcontextlost',e=>{e.preventDefault();running=false;if(raf)cancelAnimationFrame(raf),raf=0});
cv.addEventListener('webglcontextrestored',()=>{try{initWorld();running=!D.hidden;wake()}catch(_){root.classList.add('nogl')}});
const measure=()=>{docMax=Math.max(1,root.scrollHeight-innerHeight);if(visor)visorH=Math.max(1,visor.offsetHeight)};
sizeWorld();measure();running=!D.hidden;kick();
/* resize: debounced; phones ignore the URL-bar height wobble so the buffer is not reallocated while scrolling */
let rT=0,lw=innerWidth,lh=innerHeight;
const onResize=()=>{clearTimeout(rT);rT=setTimeout(()=>{measure();if(innerWidth!==lw||Math.abs(innerHeight-lh)>90||!MOB){lw=innerWidth;lh=innerHeight;
 cssW=cv.clientWidth||innerWidth;cssH=cv.clientHeight||innerHeight;const p=innerHeight>innerWidth*1.05;if(p!==PORT){PORT=p;haveCam=false}sizeWorld();if(RM&&raf===0)wake()}},120)};
if('ResizeObserver' in window){const ro=new ResizeObserver(onResize);ro.observe(cv);ro.observe(D.body);if(visor)ro.observe(visor)}else addEventListener('resize',onResize);
D.addEventListener('visibilitychange',()=>{if(D.hidden){running=false;if(raf)cancelAnimationFrame(raf),raf=0}else{running=true;wake()}});
/* home: stop drawing once the visor has fully left the screen (the last frame is pure fog, matching the page) */
if(visor&&'IntersectionObserver' in window&&!RM)new IntersectionObserver(es=>{const v=es[es.length-1].isIntersecting;if(v===visible)return;visible=v;
 if(!v){if(raf)cancelAnimationFrame(raf),raf=0;if(running)drawWorld(outP,outT,clock,hotA,1,1)}else wake()}).observe(visor);
if(!RM)['scroll','pointermove','pointerdown','keydown','touchstart'].forEach(n=>addEventListener(n,wake,{passive:true}));
if(MOB){const field=e=>e.target&&e.target.matches&&e.target.matches('input:not([type=checkbox]):not([type=radio]),textarea,select');
D.addEventListener('focusin',e=>{if(field(e))typing=true});D.addEventListener('focusout',e=>{if(field(e)){typing=false;wake()}})}
if(HOME&&!RM){setTimeout(()=>{pulseT=performance.now()},2800);setInterval(()=>{if(!D.hidden&&visible)pulseT=performance.now()},10000)}
window.cqcVoxel={get frames(){return frames},get state(){return !running?'hidden':!visible||fogged?'paused':raf?'running':'idle'},get size(){return cv.width+'×'+cv.height},get gl(){return GL2?'webgl2':'webgl'},get cam(){return camIdx}};
}else root.classList.add('nogl');
})();

/* Countdown, number count-up, reveal-on-scroll. Content stays visible without JS. */
(function () {
  'use strict';
  var reduce = window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches;

  var cd = document.querySelector('[data-countdown]');
  if (cd) {
    var target = Date.parse(cd.getAttribute('data-countdown'));
    var units = [['д', 86400], ['ч', 3600], ['мин', 60], ['сек', 1]];
    var tick = function () {
      var left = Math.floor((target - Date.now()) / 1000);
      if (!(left > 0)) { cd.hidden = true; return; }
      var html = '<span class="lbl">До старта</span>';
      units.forEach(function (u) {
        var v = Math.floor(left / u[1]); left -= v * u[1];
        html += '<span class="u"><b>' + (u[1] === 86400 ? v : String(v).padStart(2, '0')) + '</b><small>' + u[0] + '</small></span>';
      });
      cd.innerHTML = html; cd.hidden = false;
    };
    tick(); setInterval(tick, 1000);
  }

  if (reduce || !('IntersectionObserver' in window)) return;

  // Count numbers up in the key facts the first time they appear.
  var nums = [];
  document.querySelectorAll('.fact strong').forEach(function (el) {
    var node = el.firstChild;
    if (!node || node.nodeType !== 3) return;
    var raw = node.nodeValue, digits = raw.replace(/[\s ]/g, '');
    if (!/^\d+$/.test(digits) || +digits < 2) return;
    nums.push({ node: node, raw: raw, value: +digits, el: el });
  });
  var fmt = function (v, raw) { return /[\s ]/.test(raw.trim()) ? v.toLocaleString('ru-RU').replace(/ /g, ' ') : String(v); };
  var countIo = new IntersectionObserver(function (entries) {
    entries.forEach(function (e) {
      if (!e.isIntersecting) return;
      countIo.unobserve(e.target);
      nums.filter(function (n) { return n.el === e.target; }).forEach(function (n) {
        var t0 = performance.now(), dur = 1100;
        (function step(now) {
          var k = Math.min(1, (now - t0) / dur), ease = 1 - Math.pow(1 - k, 3);
          n.node.nodeValue = k < 1 ? fmt(Math.round(n.value * ease), n.raw) : n.raw;
          if (k < 1) requestAnimationFrame(step);
        })(t0);
      });
    });
  }, { threshold: 0.6 });
  nums.forEach(function (n) { countIo.observe(n.el); });

  // Reveal sections that start below the fold.
  var revealIo = new IntersectionObserver(function (entries) {
    entries.forEach(function (e) { if (e.isIntersecting) { e.target.classList.add('in'); revealIo.unobserve(e.target); } });
  }, { rootMargin: '0px 0px -8% 0px' });
  document.querySelectorAll('main .section, main .panel, main .team-card, main .bracket-round').forEach(function (el, i) {
    if (el.closest('[data-no-reveal]') || el.getBoundingClientRect().top < innerHeight) return;
    el.classList.add('fx-reveal');
    el.style.transitionDelay = (i % 3) * 70 + 'ms';
    revealIo.observe(el);
  });
})();
