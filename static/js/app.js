
function getAuthToken(){ return localStorage.getItem('qf3_token') || ''; }
function setAuthToken(t){ if(t) localStorage.setItem('qf3_token', t); else localStorage.removeItem('qf3_token'); }
function authHeaders(h){
  const headers = h ? {...h} : {};
  const t = getAuthToken();
  if(t) headers['Authorization'] = 'Bearer ' + t;
  return headers;
}
/* ═══════════════════════════════════════════════════════
   STATE & DB
═══════════════════════════════════════════════════════ */
const DB = {
  get(k){try{return JSON.parse(localStorage.getItem('qf3_'+k))}catch{return null}},
  set(k,v){localStorage.setItem('qf3_'+k,JSON.stringify(v));DB.sync()},
  del(k){localStorage.removeItem('qf3_'+k)},
  sync(){
    const user=DB.get('user');
    if(!user)return;
    const quizzes=DB.get('quizzes')||[];
    const attempts=DB.get('attempts')||[];
    const scores=DB.get('scores')||[];
    const activity=DB.get('activity')||[];
    fetch('/api/sync',{method:'POST',headers:authHeaders({'Content-Type':'application/json'}),
      body:JSON.stringify({user,quizzes,attempts,scores,activity,ts:Date.now()})}).catch(()=>{});
  }
};

let currentUser   = DB.get('user')||null;
let currentQuiz   = null;
let editingId     = null;
let playState     = {};
let exploreAll    = [];
let exploreFilter = 'all';
let aiSources     = [];
let qDraft        = [];
let aiProvider    = 'openrouter';
let activeView    = 'home';

const ddVals = {cat:'General',depth:'fast',count:'10',diff:'Mixed',type:'Mixed',focus:'Balanced',tone:'Neutral',pers:'Standard'};

function normalizeQuestion(raw){
  raw=raw||{};
  const rawType=(raw.type||'').toLowerCase();
  const isTF=rawType==='tf'||((raw.options||[]).length===2&&['true','false'].includes(String((raw.options||[])[0]||'').toLowerCase()));
  const type=isTF?'tf':(['mcq','fill','multiselect'].includes(rawType)?rawType:'mcq');
  return {
    q:String(raw.q||raw.question||raw.text||'').trim(),
    options:Array.isArray(raw.options)?raw.options.map(v=>String(v||'')):[],
    correct:type==='multiselect'?String(raw.correct||'0'):(Number.isInteger(raw.correct)?raw.correct:parseInt(raw.correct||0,10)||0),
    explanation:String(raw.explanation||''),
    type:type,
    image:String(raw.image||'')
  };
}

function normalizeQuiz(raw){
  raw=raw||{};
  return {
    ...raw,
    id:String(raw.id||''),
    title:String(raw.title||'Untitled Quiz'),
    desc:String(raw.desc||raw.description||''),
    category:String(raw.category||'General'),
    tags:Array.isArray(raw.tags)?raw.tags.map(t=>String(t||'').trim()).filter(Boolean):[],
    difficulty:String(raw.difficulty||'Mixed'),
    type:String(raw.type||'Mixed'),
    focus:String(raw.focus||'Balanced'),
    tone:String(raw.tone||'Neutral'),
    author:String(raw.author||raw.authorUsername||'Anonymous'),
    public:Boolean(raw.public ?? raw.isPublic ?? true),
    plays:Number(raw.plays ?? raw.playCount ?? 0)||0,
    likes:Number(raw.likes ?? raw.likeCount ?? 0)||0,
    questions:Array.isArray(raw.questions)?raw.questions.map(normalizeQuestion).filter(q=>q.q):[]
  };
}

function mergeQuizLists(a,b){
  const map=new Map();
  [...(Array.isArray(a)?a:[]),...(Array.isArray(b)?b:[])].forEach(item=>{
    const q=normalizeQuiz(item);
    if(!q.id)return;
    const prev=map.get(q.id);
    const prevTs=Number(prev?.updatedAt||prev?.createdAt||0);
    const nextTs=Number(q.updatedAt||q.createdAt||0);
    if(!prev||nextTs>=prevTs)map.set(q.id,q);
  });
  return [...map.values()];
}
function mergeCloudData(cloudStorage){
  if(!cloudStorage)return;
  if(cloudStorage.quizzes)DB.set('quizzes',mergeQuizLists(DB.get('quizzes')||[],cloudStorage.quizzes));
  if(cloudStorage.attempts&&cloudStorage.attempts.length){
    const local=DB.get('attempts')||[];
    const merged=[...local,...cloudStorage.attempts].sort((a,b)=>(a.date||0)-(b.date||0));
    const unique=[];
    const seen=new Set();
    for(const a of merged){const k=a.quizId+'_'+a.date;if(!seen.has(k)){seen.add(k);unique.push(a)}}
    DB.set('attempts',unique.slice(-100));
  }
  if(cloudStorage.scores&&cloudStorage.scores.length){
    const local=DB.get('scores')||[];
    DB.set('scores',[...local,...cloudStorage.scores].slice(-100));
  }
  if(cloudStorage.activity&&cloudStorage.activity.length){
    const local=DB.get('activity')||[];
    const merged=[...local,...cloudStorage.activity].sort((a,b)=>(a.ts||0)-(b.ts||0));
    const unique2=[];
    const seen2=new Set();
    for(const a of merged){const k=a.text+'_'+a.ts;if(!seen2.has(k)){seen2.add(k);unique2.push(a)}}
    DB.set('activity',unique2.slice(-50));
  }
  if(cloudStorage.progress&&cloudStorage.progress.length){
    DB.set('progress',[...(DB.get('progress')||[]),...cloudStorage.progress].slice(-50));
  }
}

/* ═══════════════════════════════════════════════════════
   TOOLS LAUNCHER
═══════════════════════════════════════════════════════ */
let toolsCategory = 'All';
let toolsQuery = '';

function allTools(){ return Array.isArray(window.QF_TOOLS) ? window.QF_TOOLS : []; }

function renderTools(){
  const grid = document.getElementById('tools-grid');
  if(!grid) return;
  const cats = Array.isArray(window.QF_TOOL_CATEGORIES) ? window.QF_TOOL_CATEGORIES : ['All'];
  const filters = document.getElementById('tools-filters');
  if(filters && !filters.dataset.ready){
    filters.innerHTML = cats.map(cat =>
      `<button class="pill${cat==='All'?' active':''}" data-cat="${esc(cat)}" onclick="setToolsCategory('${esc(cat)}')">${esc(cat)}</button>`
    ).join('');
    filters.dataset.ready = '1';
  }

  const q = toolsQuery.trim().toLowerCase();
  const rows = allTools().filter(tool => {
    if(toolsCategory !== 'All' && tool.category !== toolsCategory) return false;
    if(!q) return true;
    return [tool.name, tool.desc, tool.category, tool.slug].join(' ').toLowerCase().includes(q);
  });

  if(!rows.length){
    grid.innerHTML = '<div class="empty"><div class="empty-icon">🔍</div><div>No tools match that search.</div></div>';
  } else {
    grid.innerHTML = rows.map(tool => {
      const live = tool.status === 'live';
      return `<button class="tool-card" onclick="openTool('${esc(tool.slug)}')">
        <div class="tool-card-top">
          <span class="tool-card-icon">${tool.icon||'🧰'}</span>
          <span class="tool-status ${live?'is-live':'is-soon'}">${live?'Live':'Soon'}</span>
        </div>
        <span class="tool-card-name">${esc(tool.name)}</span>
        <span class="tool-card-desc">${esc(tool.desc)}</span>
        <span class="tool-card-foot"><span>${esc(tool.category)}</span><span>Phase ${tool.phase||'—'}</span></span>
      </button>`;
    }).join('');
  }

  const count = document.getElementById('tools-count');
  if(count) count.textContent = `Showing ${rows.length} of ${allTools().length} tools`;
}

function setToolsCategory(cat){
  toolsCategory = cat;
  document.querySelectorAll('#tools-filters .pill').forEach(pill => {
    pill.classList.toggle('active', pill.dataset.cat === cat);
  });
  renderTools();
}

function filterTools(value){
  toolsQuery = value || '';
  renderTools();
}

function openTool(slug, skipHash){
  const tool = allTools().find(item => item.slug === slug);
  if(!tool){ nav('tools'); return; }
  if(tool.route){ nav(tool.route, skipHash); return; }

  document.getElementById('tool-icon').textContent = tool.icon || '🧰';
  document.getElementById('tool-title').textContent = tool.name;
  document.getElementById('tool-desc').textContent = tool.desc;
  document.getElementById('tool-phase').textContent = 'Phase ' + (tool.phase || '—');
  document.getElementById('tool-placeholder-icon').textContent = tool.icon || '🧰';
  document.getElementById('tool-placeholder-title').textContent = tool.name + ' is on the way';
  document.getElementById('tool-placeholder-body').textContent =
    `${tool.desc} The workspace is scheduled for Patch ${tool.phase || 3} and will use the same flat QuizForge panels as every other view.`;
  document.getElementById('tool-category').textContent = tool.category;

  if(activeView !== 'tool') nav('tool', true);
  else window.scrollTo(0, 0);
  if(!skipHash){
    const path = '/tools/' + tool.slug;
    if(path !== location.pathname) history.pushState(null, '', path);
  }
}

/* ═══════════════════════════════════════════════════════
   ROUTER
═══════════════════════════════════════════════════════ */
function nav(view,skipHash){
  if(!view)view='home';
  if(activeView===view&&view!=='create')return;
  activeView=view;
  document.querySelectorAll('.view').forEach(v=>v.classList.remove('active'));
  document.querySelectorAll('.nav-lnk').forEach(l=>l.classList.remove('active'));
  const el=document.getElementById('view-'+view);
  if(el){el.classList.add('active');el.classList.add('fade-in');setTimeout(()=>el.classList.remove('fade-in'),500)}
  const lnk=document.querySelector(`[data-view="${view}"]`);if(lnk)lnk.classList.add('active');
  window.scrollTo(0,0);closeMenu();
  if(view==='explore')loadExplore();
  else if(view==='dashboard')loadDashboard();
  else if(view==='home')animateStats();
  else if(view==='tools')renderTools();
  else if(view==='lab')loadStudyLab();
  else if(view==='calc')initCalc();
  else if(view==='settings')loadSettings();
  else if(view==='create'&&!editingId)resetCreate();
  else if(view==='admin')loadAdminPanel();
  if(!skipHash){ var p='/'+view; if(p!==location.pathname)history.pushState(null,'',p); }
}

/* ═══════════════════════════════════════════════════════
   AUTH
═══════════════════════════════════════════════════════ */
function updateNav(){
  const av=document.getElementById('nav-av'),nm=document.getElementById('nav-name'),lo=document.getElementById('logout-btn'),admBtn=document.getElementById('nav-admin-btn');
  if(currentUser){
    av.textContent=(currentUser.displayName||currentUser.username)[0].toUpperCase();
    nm.textContent=currentUser.displayName||currentUser.username;
    if(lo)lo.style.display='inline-flex';
    if(admBtn)admBtn.style.display=currentUser.isAdmin?'inline-flex':'none';
  }else{av.textContent='?';nm.textContent='Sign In';if(lo)lo.style.display='none';if(admBtn)admBtn.style.display='none'}
}
function handleUserBtn(){currentUser?nav('dashboard'):openModal('modal-login')}
function switchLoginTab(tab,btn){
  document.querySelectorAll('#modal-login .tab-btn').forEach(b=>b.classList.remove('active'));
  btn.classList.add('active');
  document.getElementById('login-signin').classList.toggle('active',tab==='signin');
  document.getElementById('login-signup').classList.toggle('active',tab==='signup');
  document.getElementById('si-error').style.display='none';
  document.getElementById('su-error').style.display='none';
}
async function doSignIn(){
  const u=document.getElementById('si-user').value.trim();
  const p=document.getElementById('si-pass').value;
  const err=document.getElementById('si-error');
  err.style.display='none';
  if(!u||!p){err.textContent='Fill in all fields';err.style.display='block';return}
  try{
    const r=await fetch('/api/auth/signin',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({username:u,password:p})});
    if(!r.ok){const d=await r.json().catch(()=>({}));err.textContent=d.detail||'Sign in failed';err.style.display='block';return}
    const data=await r.json();
    if(data.token) setAuthToken(data.token);
    currentUser={...data.user,joinedAt:Date.now()};
    const r2=await fetch('/api/users/'+encodeURIComponent(u),{headers:authHeaders()});
    if(r2.ok){const d2=await r2.json();const s=d2.storage||{};mergeCloudData(s);if(d2.user){currentUser={...currentUser,email:d2.user.email||currentUser.email||'',avatarUrl:d2.user.avatarUrl||'',bio:d2.user.bio||'',isAdmin:!!d2.user.isAdmin}}}
    DB.set('user',currentUser);updateNav();closeModal('modal-login');
    toast('👋 Welcome back!');nav('dashboard');
  }catch(e){err.textContent='Network error';err.style.display='block'}
}
async function doSignUp(){
  const u=document.getElementById('su-user').value.trim();
  const d=document.getElementById('su-display').value.trim()||u;
  const p=document.getElementById('su-pass').value;
  const err=document.getElementById('su-error');
  err.style.display='none';
  if(!u||!/^[a-zA-Z0-9_]+$/.test(u)){err.textContent='Letters, numbers and underscores only';err.style.display='block';return}
  if(p.length<8){err.textContent='Password must be at least 8 characters';err.style.display='block';return}
  try{
    const r=await fetch('/api/auth/signup',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({username:u,password:p,displayName:d})});
    if(!r.ok){const e=await r.json().catch(()=>({}));err.textContent=e.detail||'Sign up failed';err.style.display='block';return}
    const suData = await r.json().catch(()=>({}));
    if(suData.token) setAuthToken(suData.token);
    currentUser={...(suData.user||{}),username:u,displayName:d,joinedAt:Date.now(),isAdmin:!!(suData.user&&suData.user.isAdmin)};
    DB.set('user',currentUser);updateNav();closeModal('modal-login');
    toast('🎉 Account created! Welcome, '+d+'!');nav('dashboard');
  }catch(e){err.textContent='Network error';err.style.display='block'}
}
async function loadOAuthProviders(){
  const stack=document.getElementById('oauth-stack');
  const divider=document.getElementById('oauth-divider');
  if(!stack)return;
  try{
    const r=await fetch('/api/auth/oauth/providers');
    if(!r.ok)return;
    const d=await r.json();
    const available=Array.isArray(d.providers)?d.providers:[];
    stack.querySelectorAll('[data-oauth-provider]').forEach(btn=>{
      btn.style.display=available.includes(btn.dataset.oauthProvider)?'':'none';
    });
    const anyVisible=available.length>0;
    stack.style.display=anyVisible?'':'none';
    if(divider)divider.style.display=anyVisible?'':'none';
  }catch{}
}
function oauthStart(provider, link){
  window.location.href='/auth/'+provider+'/start'+(link?'?link=1':'');
}
async function oauthToggle(provider){
  if(!currentUser){openModal('modal-login');return}
  const state=document.getElementById('oauth-'+provider+'-state');
  if(state&&state.dataset.linked==='1'){
    if(!await confirmAsync('Unlink '+provider,'Remove '+provider+' from this account? You can link it again later.'))return;
    try{
      const r=await fetch('/api/me/oauth/'+provider,{method:'DELETE',headers:authHeaders()});
      const d=await r.json().catch(()=>({}));
      if(!r.ok){toast('⚠️ '+(d.detail||'Could not unlink'),'warn');return}
      toast('✅ '+provider+' unlinked');loadOAuthSettings();
    }catch{toast('⚠️ Network error','warn')}
    return;
  }
  oauthStart(provider,true);
}
async function loadOAuthSettings(){
  if(!currentUser)return;
  try{
    const r=await fetch('/api/me/oauth',{headers:authHeaders()});
    if(!r.ok)return;
    const d=await r.json();
    const available=Array.isArray(d.available)?d.available:[];
    for(const provider of ['google','github']){
      const acct=(d.accounts||[]).find(a=>a.provider===provider);
      const state=document.getElementById('oauth-'+provider+'-state');
      const btn=document.getElementById('oauth-'+provider+'-btn');
      if(!state||!btn)continue;
      state.dataset.linked=acct?'1':'0';
      state.textContent=acct?('Linked'+(acct.email?' · '+acct.email:'')):(available.includes(provider)?'Not linked':'Unavailable');
      btn.textContent=acct?'Unlink':'Link';
      btn.disabled=!acct&&!available.includes(provider);
    }
  }catch{}
}
async function doLogout(){
  try{await fetch('/api/auth/signout',{method:'POST',headers:authHeaders()})}catch{}
  currentUser=null;DB.del('user');setAuthToken(null);
  document.getElementById('logout-btn').style.display='none';
  updateNav();nav('home');toast('👋 Logged out');
}
async function doForgotPassword(){
  const q=document.getElementById('forgot-input').value.trim();
  const err=document.getElementById('forgot-error');
  const ok=document.getElementById('forgot-success');
  err.style.display='none';ok.style.display='none';
  if(!q){err.textContent='Enter your email or username';err.style.display='block';return}
  try{
    const r=await fetch('/api/auth/forgot-password',{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({email:q,username:q,baseUrl:window.location.origin})});
    const d=await r.json();
    if(!r.ok){err.textContent=d.detail||'Failed';err.style.display='block';return}
    if(d.reset_link){
      ok.innerHTML='Email unavailable in dev mode. Use this link: <a href="'+d.reset_link+'" style="color:var(--gold)">Reset Password</a>';
    }else{
      ok.textContent=d.message||'Check your email for a reset link.';
    }
    ok.style.display='block';
  }catch(e){err.textContent='Network error';err.style.display='block'}
}
async function doResetPassword(){
  const token=new URL(window.location.href).searchParams.get('reset_token')||new URL(window.location.href).searchParams.get('token');
  if(!token){document.getElementById('reset-error').textContent='No reset token found';document.getElementById('reset-error').style.display='block';return}
  const pw=document.getElementById('forgot-new-pass').value;
  const err=document.getElementById('reset-error');const ok=document.getElementById('reset-success');
  err.style.display='none';ok.style.display='none';
  if(pw.length<8){err.textContent='Password must be at least 8 characters';err.style.display='block';return}
  try{
    const r=await fetch('/api/auth/reset-password',{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({token,password:pw})});
    const d=await r.json();
    if(!r.ok){err.textContent=d.detail||'Failed';err.style.display='block';return}
    ok.textContent='Password reset successful! You can now sign in.';ok.style.display='block';
    setTimeout(()=>{closeModal('modal-forgot');window.history.replaceState({},'','/')},2000);
  }catch(e){err.textContent='Network error';err.style.display='block'}
}
function showResetForm(){
  const token=new URL(window.location.href).searchParams.get('reset_token')||new URL(window.location.href).searchParams.get('token');
  if(!token)return;
  document.getElementById('forgot-step-email').style.display='none';
  document.getElementById('forgot-step-reset').style.display='block';
  openModal('modal-forgot');
}

/* ═══════════════════════════════════════════════════════
   HOME STATS
═══════════════════════════════════════════════════════ */
async function animateStats(){
  try{
    const r=await fetch('/api/stats');
    if(r.ok){
      const stats=await r.json();
      animN('s-quizzes',Number(stats.quizzes||0));
      animN('s-plays',Number(stats.plays||0));
      animN('s-users',Number(stats.users||0));
      return;
    }
  }catch{}
  const quizzes=(DB.get('quizzes')||[]).map(normalizeQuiz);
  const plays=quizzes.reduce((a,q)=>a+(q.plays||0),0);
  animN('s-quizzes',quizzes.length);
  animN('s-plays',plays);
  animN('s-users',currentUser?1:0);
}
function animN(id,target){
  const el=document.getElementById(id);if(!el)return;
  let c=0;const step=Math.ceil(target/40);
  const t=setInterval(()=>{c=Math.min(c+step,target);el.textContent=c.toLocaleString();if(c>=target)clearInterval(t)},28);
}

/* ═══════════════════════════════════════════════════════
   EXPLORE
═══════════════════════════════════════════════════════ */
async function loadExplore(){
  const grid=document.getElementById('explore-grid');
  grid.innerHTML='<div style="grid-column:1/-1;text-align:center;padding:56px 0"><div class="spinner"></div></div>';
  try{
    const r=await fetch('/api/public/quizzes');
    if(r.ok){const d=await r.json();exploreAll=(d.quizzes||[]).map(normalizeQuiz)}
  }catch{}
  const local=(DB.get('quizzes')||[]).map(normalizeQuiz).filter(q=>q.public);
  exploreAll=mergeQuizLists(exploreAll,local);
  renderExplore();
}
function filterQ(el,cat){
  document.querySelectorAll('.pill').forEach(p=>p.classList.remove('active'));
  el.classList.add('active');exploreFilter=cat;renderExplore();
}
function renderExplore(){
  const grid=document.getElementById('explore-grid');
  const list=exploreFilter==='all'?exploreAll:exploreAll.filter(q=>(q.category||'general').toLowerCase()===exploreFilter);
  if(!list.length){grid.innerHTML='<div class="empty"><div class="empty-icon">🔍</div><div style="font-family:var(--head);font-size:22px;margin-bottom:7px">No quizzes</div><p>Try a different filter or create your own!</p></div>';return}
  grid.innerHTML=list.map(q=>quizCardHTML(q)).join('');
}
const catEmoji={science:'🔬',history:'📜',tech:'💻',language:'🌍',maths:'📐',general:'🎯'};
function quizCardHTML(q){
  const em=catEmoji[(q.category||'general').toLowerCase()]||'📚';
  return`<div class="quiz-card" onclick="openDetail('${q.id}')">
    <div class="quiz-banner"></div>
    <div class="quiz-body">
      <div class="quiz-meta"><span class="badge badge-gold">${em} ${q.category||'General'}</span><span class="badge badge-${q.difficulty==='Easy'?'green':q.difficulty==='Hard'?'red':'gold'}">${q.difficulty||'Medium'}</span></div>
      <div class="quiz-title">${esc(q.title)}</div>
      <div class="quiz-desc">${esc((q.desc||'').slice(0,90))}${(q.desc||'').length>90?'…':''}</div>
      <div class="quiz-foot">
        <div class="quiz-author"><div class="avatar" style="width:19px;height:19px;font-size:9px;border-radius:5px">${(q.author||'A')[0].toUpperCase()}</div>${esc(q.author||'Anonymous')}</div>
        <div class="quiz-stats"><span class="qstat">▶ ${(q.plays||0).toLocaleString()}</span><span class="qstat">❤ ${(q.likes||0).toLocaleString()}</span>${q.questions?`<span class="qstat">${q.questions.length}Q</span>`:''}</div>
      </div>
    </div>
  </div>`;
}

/* ═══════════════════════════════════════════════════════
   DASHBOARD
═══════════════════════════════════════════════════════ */
function loadDashboard(){
  if(!currentUser){openModal('modal-login');return}
  const u=currentUser;
  document.getElementById('dash-av').textContent=(u.displayName||u.username)[0].toUpperCase();
  document.getElementById('dash-name').textContent=u.displayName||u.username;
  document.getElementById('dash-user').textContent='@'+u.username;
  const quizzes=(DB.get('quizzes')||[]).map(normalizeQuiz).filter(q=>q.author===u.username);
  const plays=quizzes.reduce((a,q)=>a+(q.plays||0),0);
  const likes=quizzes.reduce((a,q)=>a+(q.likes||0),0);
  const scores=DB.get('scores')||[];
  const avg=scores.length?Math.round(scores.slice(-10).reduce((a,s)=>a+s,0)/Math.min(scores.length,10))+'%':'—';
  animN('ds-cr',quizzes.length);animN('ds-pl',plays);animN('ds-li',likes);
  document.getElementById('ds-sc').textContent=avg;
  const ql=document.getElementById('my-q-list');
  ql.innerHTML=quizzes.length?quizzes.map(q=>`
    <div class="dash-row">
      <div class="dash-row-icon">📝</div>
      <div class="dash-row-info" onclick="openDetail('${q.id}')">
        <div class="dash-row-name">${esc(q.title)}</div>
        <div class="dash-row-meta">${(q.questions||[]).length}Q · ${q.public?'🌐 Public':'🔒 Draft'} · ${q.plays||0} plays</div>
      </div>
      <div style="display:flex;gap:6px;flex-shrink:0">
        <button class="btn btn-ghost btn-icon btn-sm" onclick="editQuiz('${q.id}')" title="Edit">✏️</button>
        <button class="btn btn-ghost btn-icon btn-sm" onclick="deleteQuiz('${q.id}')" title="Delete">🗑</button>
      </div>
    </div>`).join('')
    :'<p style="color:var(--dim);font-size:13.5px;padding:14px 0">No quizzes yet.</p>';
  const activity=DB.get('activity')||[];
  const al=document.getElementById('act-list');
  al.innerHTML=activity.length?activity.slice(-5).reverse().map(a=>`
    <div class="act-item">
      <div class="act-dot">${{play:'▶️',create:'✨',like:'❤️'}[a.type]||'•'}</div>
      <div><div class="act-text">${a.text}</div><div class="act-time">${timeAgo(a.ts)}</div></div>
    </div>`).join('')
    :'<p style="color:var(--dim);font-size:13.5px">No activity yet.</p>';
}
function timeAgo(ts){
  const d=Date.now()-ts,m=Math.floor(d/60000);
  if(m<1)return'just now';if(m<60)return m+'m ago';
  const h=Math.floor(m/60);if(h<24)return h+'h ago';
  return Math.floor(h/24)+'d ago';
}

/* ═══════════════════════════════════════════════════════
   CREATE / EDIT
═══════════════════════════════════════════════════════ */
function resetCreate(){
  editingId=null;qDraft=[];aiSources=[];
  document.getElementById('q-title').value='';
  document.getElementById('q-desc').value='';
  document.getElementById('q-tags').value='';
  document.getElementById('q-public').checked=false;
  document.getElementById('create-title').textContent='Create Quiz';
  document.getElementById('edit-badge').style.display='none';
  selDD('cat','General');
  selDD('diff','Mixed');
  selDD('type','Mixed');
  selDD('focus','Balanced');
  selDD('tone','Neutral');
  selCount(10);
  document.getElementById('q-list').innerHTML='';
  document.getElementById('chips').innerHTML='<span style="font-size:12.5px;color:var(--dim)">No sources yet</span>';
  document.getElementById('import-url').value='';document.getElementById('import-text').value='';document.getElementById('import-status').style.display='none';
  addQ();
}
function editQuiz(id){
  const quizzes=DB.get('quizzes')||[];
  const quiz=quizzes.find(q=>q.id===id);if(!quiz)return;
  const nq=normalizeQuiz(quiz);
  editingId=id;qDraft=JSON.parse(JSON.stringify(nq.questions||[]));
  document.getElementById('q-title').value=nq.title||'';
  document.getElementById('q-desc').value=nq.desc||'';
  document.getElementById('q-tags').value=(nq.tags||[]).join(', ');
  document.getElementById('q-public').checked=nq.public||false;
  document.getElementById('create-title').textContent='Edit Quiz';
  document.getElementById('edit-badge').style.display='flex';
  selDD('cat',nq.category||'General');
  selDD('diff',nq.difficulty||'Mixed');
  selDD('type',nq.type||'Mixed');
  selDD('focus',nq.focus||'Balanced');
  selDD('tone',nq.tone||'Neutral');
  renderQList();nav('create');
}
function deleteQuiz(id){
  confirm2('Delete Quiz','This will permanently delete this quiz. Are you sure?',()=>{
    let quizzes=DB.get('quizzes')||[];
    DB.set('quizzes',quizzes.filter(q=>q.id!==id));
    toast('🗑 Deleted');loadDashboard();
  });
}
function addQ(tmpl=null){
  qDraft.push(tmpl||{q:'',options:['','','',''],correct:0,explanation:'',type:'mcq'});
  renderQList();
}
function renderQList(){
  const c=document.getElementById('q-list');c.innerHTML='';
  qDraft.forEach((q,i)=>{
    const div=document.createElement('div');div.className='q-item';
    const typeLabels={tf:'True/False',mcq:'Multiple Choice',fill:'Fill in the Blank',multiselect:'Multiple Select'};
    const isMS=q.type==='multiselect';
    const msCorrectArr=isMS?(q.correct||'').split(',').filter(Boolean):[];
    div.innerHTML=`
      <div class="q-item-hd">
        <div class="q-num">${i+1}</div>
        <div style="flex:1;font-size:12.5px;font-weight:600;color:var(--muted)">${typeLabels[q.type]||'Multiple Choice'}</div>
        <button class="btn btn-ghost btn-icon btn-sm" onclick="removeQ(${i})" style="color:var(--dim)">✕</button>
      </div>
      <label class="label">Question</label>
      <input class="input" value="${esc(q.q)}" onchange="qDraft[${i}].q=this.value" placeholder="Enter your question..." style="margin-bottom:9px"/>
      ${q.image?`<div style="position:relative;margin-bottom:9px;display:inline-block"><img src="${esc(q.image)}" style="max-height:120px;border-radius:var(--rs);border:1px solid var(--border)"/><button class="btn btn-ghost btn-icon btn-sm" onclick="qDraft[${i}].image='';renderQList()" style="position:absolute;top:-6px;right:-6px;background:var(--bg);border-radius:50%;padding:2px;font-size:12px">✕</button></div>`:''}
      <button class="btn btn-ghost btn-sm" onclick="document.getElementById('q-img-${i}').click()" style="margin-bottom:9px;font-size:12px">🖼 ${q.image?'Change Image':'Add Image'}</button>
      <input type="file" id="q-img-${i}" accept="image/*" style="display:none" onchange="addQuestionImage(${i},this)"/>
      <label class="label">${isMS?'Options (choose all correct)':q.type==='fill'?'Accepted Answers (first is canonical)':'Options'}</label>
      <div class="opt-grid">
        ${['A','B','C','D'].map((lt,oi)=>`
          <div class="opt-wrap ${isMS?msCorrectArr.includes(String(oi))?'correct':'':q.correct===oi?'correct':''}">
            <span class="opt-char">${lt}</span>
            <input class="input" value="${esc(q.options[oi]||'')}" onchange="qDraft[${i}].options[${oi}]=this.value" placeholder="${q.type==='fill'?'Accepted answer...':'Option '+lt+'...'}"/>
          </div>`).join('')}
      </div>
      <div class="correct-sel">
        <span>${isMS?'Correct (toggle):':'Correct:'}</span>
        ${['A','B','C','D'].map((lt,oi)=>`<button class="cbtn ${isMS?msCorrectArr.includes(String(oi))?'active':'':q.correct===oi?'active':''}" onclick="setCorrect(${i},${oi})">${lt}</button>`).join('')}
      </div>
      <label class="label" style="margin-top:7px">Explanation (optional)</label>
      <input class="input" value="${esc(q.explanation||'')}" onchange="qDraft[${i}].explanation=this.value" placeholder="Why is this answer correct?"/>
    `;
    c.appendChild(div);
  });
}
function setCorrect(qi,oi){
  const q=qDraft[qi];
  if(q.type==='multiselect'){
    const arr=(q.correct||'').split(',').filter(Boolean);
    const idx=arr.indexOf(String(oi));
    if(idx>=0)arr.splice(idx,1);else arr.push(String(oi));
    q.correct=arr.length?arr.sort().join(','):'0';
  } else {
    q.correct=oi;
  }
  renderQList()
}
function removeQ(i){qDraft.splice(i,1);renderQList()}
function addQuestionImage(i,input){
  const file=input.files&&input.files[0];
  if(!file)return;
  const reader=new FileReader();
  reader.onload=function(e){qDraft[i].image=e.target.result;renderQList()};
  reader.readAsDataURL(file);
}

/* ═══════════════════════════════════════════════════════
   AI PROVIDER
═══════════════════════════════════════════════════════ */
function selectProvider(p){
  aiProvider=p;
  document.querySelectorAll('.pcard').forEach(c=>c.classList.remove('active'));
  document.getElementById('pcard-'+p).classList.add('active');
  document.getElementById('autron-opts').style.display=p==='autron'?'block':'none';
  document.getElementById('pcard-openrouter').querySelector('.pcard-check').textContent=p==='openrouter'?'✓':'';
  document.getElementById('pcard-autron').querySelector('.pcard-check').textContent=p==='autron'?'✓':'';
}

/* ═══════════════════════════════════════════════════════
   SOURCES
═══════════════════════════════════════════════════════ */
function switchSrc(type,btn){
  document.querySelectorAll('.src-tab').forEach(b=>b.classList.remove('active'));
  btn.classList.add('active');
  ['text','url','file'].forEach(t=>document.getElementById('src-'+t).style.display=t===type?'block':'none');
}
function addSrc(type){
  if(type==='text'){
    const txt=document.getElementById('ai-text').value.trim();
    if(!txt){toast('⚠️ Enter some text first','warn');return}
    aiSources.push({type:'text',content:txt,is_image:false});
    document.getElementById('ai-text').value='';
  } else if(type==='url'){
    const url=document.getElementById('ai-url').value.trim();
    if(!url.startsWith('http')){toast('⚠️ Enter a valid URL','warn');return}
    aiSources.push({type:'url',content:url,is_image:false});
    document.getElementById('ai-url').value='';
  }
  renderChips();
}
function handleDrop(e){
  e.preventDefault();document.getElementById('upload-zone').classList.remove('drag-over');
  handleFiles(e.dataTransfer.files);
}
async function handleFiles(files){
  for(const file of files){
    toast(`📂 Uploading ${file.name}...`,'info');
    try{
      const fd=new FormData();fd.append('file',file);
      const r=await fetch('/api/ai/upload',{method:'POST',body:fd});
      if(!r.ok){toast(`⚠️ Failed to upload ${file.name}`,'warn');continue}
      const d=await r.json();
      d.filename=file.name;
      aiSources.push(d);
      renderChips();
      toast(`✅ Added ${file.name}`);
    }catch(e){toast(`⚠️ Error: ${e.message}`,'warn')}
  }
  document.getElementById('file-hidden').value='';
}
function renderChips(){
  const c=document.getElementById('chips');
  if(!aiSources.length){c.innerHTML='<span style="font-size:12.5px;color:var(--dim)">No sources yet</span>';return}
  c.innerHTML=aiSources.map((s,i)=>{
    const icon=s.is_image?'🖼️':s.type==='url'?'🔗':s.type==='text'?'📄':'📂';
    const cls=s.is_image?'chip chip-img':'chip';
    const label=(s.filename||s.content||'source').slice(0,28);
    return`<div class="${cls}"><span>${icon} ${esc(label)}</span><button onclick="removeSrc(${i})">✕</button></div>`;
  }).join('');
}
function removeSrc(i){aiSources.splice(i,1);renderChips()}

/* ═══════════════════════════════════════════════════════
   AI GENERATE
═══════════════════════════════════════════════════════ */
async function generateAI(){
  if(!aiSources.length){toast('⚠️ Add at least one source','warn');return}
  const btn=document.getElementById('gen-btn');
  const status=document.getElementById('ai-status');
  const statusText=document.getElementById('ai-status-text');
  btn.disabled=true;status.classList.add('on');
  statusText.textContent=aiProvider==='autron'?'AuTron 5 Neo is thinking...':'AI is generating...';
  try{
    const payload={
      sources:aiSources,provider:aiProvider,
      autron_mode:ddVals.depth,
      count:parseInt(ddVals.count),
      difficulty:ddVals.diff,type:ddVals.type,
      focus:ddVals.focus,tone:ddVals.tone,personality:ddVals.pers
    };
    const r=await fetch('/api/ai/generate',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
    if(!r.ok){const err=await r.json().catch(()=>({}));toast('⚠️ '+(err.detail||'AI error'),'warn');return}
    const d=await r.json();
    let questions=d.questions||parseQFromRaw(d.response||'');
    if(questions&&questions.length){
      qDraft=[...qDraft,...questions];renderQList();
      switchTab('manual',document.querySelector('#create-tabs .tab-btn'));
      toast(`✨ Generated ${questions.length} questions!`);
    }else{toast('⚠️ Could not parse AI response — try again','warn')}
  }catch(e){toast('⚠️ Network error: '+e.message,'warn')}
  finally{btn.disabled=false;status.classList.remove('on')}
}
function parseQFromRaw(raw){
  try{
    const parsed=JSON.parse((raw||'').replace(/^```(?:json)?\s*|\s*```$/g,'').trim());
    if(Array.isArray(parsed))return parsed.map(normalizeQuestion);
    if(Array.isArray(parsed?.questions))return parsed.questions.map(normalizeQuestion);
  }catch{}
  const m=(raw||'').match(/\[[\s\S]*\]/);
  if(m){try{return JSON.parse(m[0]).map(normalizeQuestion)}catch{}}
  return [];
}

async function doImport(){
  const url=document.getElementById('import-url').value.trim();
  const text=document.getElementById('import-text').value.trim();
  const btn=document.getElementById('import-btn');
  const status=document.getElementById('import-status');
  if(!url&&!text){toast('⚠️ Enter a URL or paste text','warn');return}
  btn.disabled=true;status.style.display='block';status.innerHTML='<div class="pulse" style="display:inline-block;margin-right:9px"></div>Importing...';
  try{
    const r=await fetch('/api/import',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({url,text})});
    if(!r.ok){const e=await r.json().catch(()=>({}));status.innerHTML='<span style="color:#ff8888">'+(e.detail||'Import failed')+'</span>';return}
    const d=await r.json();
    if(d.questions&&d.questions.length){
      qDraft=[...qDraft,...d.questions];renderQList();
      switchTab('manual',document.querySelector('#create-tabs .tab-btn'));
      status.innerHTML='<span style="color:#7eda96">✅ Imported '+d.count+' questions!</span>';
      setTimeout(()=>{status.style.display='none'},3000);
    }else{status.innerHTML='<span style="color:#ff8888">No questions found</span>'}
  }catch(e){status.innerHTML='<span style="color:#ff8888">Network error</span>'}
  finally{btn.disabled=false}
}

function saveQuiz(publish){
  if(!currentUser){openModal('modal-login');return}
  const title=document.getElementById('q-title').value.trim();
  if(!title){toast('⚠️ Add a title','warn');return}
  if(!qDraft.length){toast('⚠️ Add at least one question','warn');return}
  const quizzes=DB.get('quizzes')||[];
  const now=Date.now();
  const id=editingId||'qf3_'+now+'_'+Math.random().toString(36).slice(2,7);
  const isEdit=!!editingId;
  const existing=isEdit?quizzes.find(q=>q.id===id)||{}:{};
  const tags=document.getElementById('q-tags').value.split(',').map(t=>t.trim()).filter(Boolean);
  const quiz={
    id,title,desc:document.getElementById('q-desc').value.trim(),
    category:ddVals.cat,tags,difficulty:ddVals.diff,type:ddVals.type,focus:ddVals.focus,tone:ddVals.tone,
    questions:qDraft,author:currentUser.username,
    public:document.getElementById('q-public').checked||publish,
    createdAt:isEdit?(existing.createdAt||now):now,
    updatedAt:now,plays:existing.plays||0,likes:existing.likes||0,
  };
  if(isEdit){const idx=quizzes.findIndex(q=>q.id===id);if(idx>=0)quizzes[idx]=quiz;else quizzes.push(quiz)}
  else{quizzes.push(quiz);addActivity('create',`Created <strong>"${title}"</strong>`)}
  DB.set('quizzes',quizzes);
  toast('✅ Quiz '+(publish?'published':'saved as draft')+'!');
  editingId=null;nav('dashboard');
}

/* ═══════════════════════════════════════════════════════
   DETAIL
═══════════════════════════════════════════════════════ */
function openDetail(id){
  const all=[...(DB.get('quizzes')||[]),...exploreAll];
  const q=all.find(q=>q.id===id);if(!q){toast('⚠️ Not found','warn');return}
  currentQuiz=q;
  document.getElementById('d-title').textContent=q.title;
  document.getElementById('d-desc').textContent=q.desc||'';
  document.getElementById('d-cat').textContent=q.category||'General';
  document.getElementById('d-diff').textContent=q.difficulty||'Medium';
  document.getElementById('d-type').textContent=q.type||'Mixed';
  document.getElementById('d-qc').textContent=(q.questions||[]).length+' questions';
  document.getElementById('d-auth').textContent=q.author||'Anonymous';
  document.getElementById('d-plays').textContent=(q.plays||0).toLocaleString()+' plays';
  document.getElementById('d-likes').textContent=(q.likes||0).toLocaleString();
  document.getElementById('d-edit-btn').style.display=(currentUser&&currentUser.username===q.author)?'flex':'none';
  const prev=document.getElementById('d-preview');
  const qs=(q.questions||[]).slice(0,3);
  prev.innerHTML=qs.length?qs.map((qu,i)=>`<div class="prev-q"><span class="prev-num">Q${i+1}</span><span>${esc(qu.q)}</span></div>`).join('')
    :'<p style="color:var(--muted);font-size:13.5px">No preview.</p>';
  nav('detail');
}
function editCurrent(){if(currentQuiz)editQuiz(currentQuiz.id)}
function remixQuiz(){
  if(!currentUser){openModal('modal-login');return}
  if(!currentQuiz)return;
  editingId=null;qDraft=JSON.parse(JSON.stringify(currentQuiz.questions||[]));
  document.getElementById('q-title').value=currentQuiz.title+' (Remix)';
  document.getElementById('q-desc').value=currentQuiz.desc||'';
  document.getElementById('create-title').textContent='Remix Quiz';
  renderQList();nav('create');toast('🔀 Remix it — make it yours!');
}
function likeQuiz(){
  if(!currentQuiz)return;
  const quizzes=DB.get('quizzes')||[];
  const idx=quizzes.findIndex(q=>q.id===currentQuiz.id);
  if(idx>=0){quizzes[idx].likes=(quizzes[idx].likes||0)+1;DB.set('quizzes',quizzes)}
  document.getElementById('d-likes').textContent=((currentQuiz.likes||0)+1).toLocaleString();
  toast('❤️ Liked!');
}

/* ═══════════════════════════════════════════════════════
   PLAY ENGINE
═══════════════════════════════════════════════════════ */
function startPlay(mode){
  if(!currentQuiz||!(currentQuiz.questions||[]).length){toast('⚠️ No questions in this quiz','warn');return}
  const quizzes=DB.get('quizzes')||[];
  const idx=quizzes.findIndex(q=>q.id===currentQuiz.id);
  if(idx>=0){quizzes[idx].plays=(quizzes[idx].plays||0)+1;DB.set('quizzes',quizzes)}
  currentQuiz.plays=(currentQuiz.plays||0)+1;
  addActivity('play',`Played <strong>"${currentQuiz.title}"</strong> in ${mode} mode`);
  const allQ=shuffle([...currentQuiz.questions]);
  playState={mode,questions:allQ,current:0,score:0,
    wrong:[],streak:0,mastered:new Set(),startTime:Date.now(),timer:null,elapsed:0,answered:false,
    answers:[],adaptiveLevel:5,lastAnswerTime:Date.now()};
  document.getElementById('play-title').textContent=currentQuiz.title;
  const b=document.getElementById('play-badge');
  const badges={study:'📖 Study',test:'⏱ Test',practice:'🔥 Practice',adaptive:'🧠 Adaptive'};
  b.textContent=badges[mode]||'🎮 Play';
  b.className='badge play-mode-badge '+(mode==='study'?'badge-green':mode==='test'?'badge-gold':mode==='adaptive'?'badge-gold':'badge-red');
  document.getElementById('play-q-screen').style.display='block';
  document.getElementById('play-res-screen').style.display='none';
  const showMastery=mode==='practice'||mode==='adaptive';
  document.getElementById('mastery-wrap').style.display=showMastery?'flex':'none';
  if(mode==='adaptive')document.getElementById('streak-el').textContent='🎯 Level 5/10';
  const timerEl=document.getElementById('play-timer');
  if(mode==='test'){timerEl.style.display='block';playState.timer=setInterval(updateTimer,1000)}
  else timerEl.style.display='none';
  nav('play');renderQ();
}
function shuffle(arr){for(let i=arr.length-1;i>0;i--){const j=Math.floor(Math.random()*(i+1));[arr[i],arr[j]]=[arr[j],arr[i]]}return arr}
function updateTimer(){
  playState.elapsed++;
  const m=Math.floor(playState.elapsed/60),s=playState.elapsed%60;
  const el=document.getElementById('play-timer');
  el.textContent=m+':'+s.toString().padStart(2,'0');
  el.className='play-timer'+(playState.elapsed>300?' warn':'');
}
function renderQ(){
  const ps=playState,q=ps.questions[ps.current],type=q.type||'mcq';
  if(!q){endPlay();return}
  ps.answered=false;
  const total=ps.questions.length;
  document.getElementById('q-counter').textContent=`Question ${ps.current+1} of ${total}`;
  document.getElementById('q-text').textContent=q.q;
  var imgEl=document.getElementById('q-image');
  if(q.image){imgEl.innerHTML='<img src="'+esc(q.image)+'" style="max-height:200px;border-radius:var(--rs);border:1px solid var(--border);margin-bottom:14px;max-width:100%"/>';imgEl.style.display='block'}
  else imgEl.style.display='none';
  document.getElementById('prog-fill').style.width=((ps.current/total)*100)+'%';
  document.getElementById('next-btn').style.display='none';
  document.getElementById('exp-area').innerHTML='';
  if(ps.mode==='practice'){
    document.getElementById('mastery-fill').style.width=Math.round((ps.mastered.size/currentQuiz.questions.length)*100)+'%';
    document.getElementById('streak-el').textContent=`🔥 ${ps.streak} streak`;
  }
  if(ps.mode==='adaptive'){
    const p=Math.min(ps.adaptiveLevel/10*100,100);
    document.getElementById('mastery-fill').style.width=p+'%';
    const labels={1:'🟢 Easy',2:'🟢 Easy',3:'🟢 Easy',4:'🟡 Medium',5:'🟡 Medium',6:'🟡 Medium',7:'🟠 Hard',8:'🟠 Hard',9:'🔴 Expert',10:'🔴 Expert'};
    document.getElementById('streak-el').textContent='🎯 '+labels[ps.adaptiveLevel]||'🎯 Level '+ps.adaptiveLevel+'/10';
  }
  const opts=q.options||['True','False'];
  if(type==='fill'){
    document.getElementById('opts-list').innerHTML='<div style="margin:20px 0"><input class="input" id="fill-input" placeholder="Type your answer..." style="width:100%;padding:14px;font-size:16px;box-sizing:border-box" onkeydown="if(event.key===\'Enter\')answerFill()"/><button class="btn btn-primary" onclick="answerFill()" style="margin-top:12px;width:100%">Submit Answer</button></div>';
  }else if(type==='multiselect'){
    ps.msSelected=new Set();
    document.getElementById('opts-list').innerHTML=opts.map((opt,i)=>`
      <button class="opt-btn" onclick="toggleMS(${i})" data-idx="${i}">
        <span class="opt-letter">${'ABCD'[i]||i}</span><span>${esc(opt)}</span>
      </button>`).join('')+'<button class="btn btn-primary" onclick="answerMS()" style="margin-top:14px;width:100%">Submit Selection</button>';
  }else{
    document.getElementById('opts-list').innerHTML=opts.map((opt,i)=>`
      <button class="opt-btn" onclick="answerQ(${i})">
        <span class="opt-letter">${'ABCD'[i]||i}</span><span>${esc(opt)}</span>
      </button>`).join('');
  }
}
function answerQ(idx){
  if(playState.answered)return;
  playState.answered=true;
  const q=playState.questions[playState.current];
  const correct=idx===q.correct;
  document.querySelectorAll('.opt-btn').forEach((btn,i)=>{
    btn.disabled=true;
    if(i===q.correct)btn.classList.add('correct');
    else if(i===idx&&!correct)btn.classList.add('wrong');
  });
  if(correct){playState.score++;playState.streak++;if(playState.mode==='practice')playState.mastered.add(playState.current)}
  else{playState.streak=0;if(playState.mode==='practice')playState.wrong.push(playState.current)}
  if(playState.mode==='adaptive'){
    if(correct&&playState.streak>=2)playState.adaptiveLevel=Math.min(10,playState.adaptiveLevel+1);
    else if(!correct)playState.adaptiveLevel=Math.max(1,playState.adaptiveLevel-1);
    if(!correct)playState.wrong.push(playState.current);
  }
  playState.answers.push({questionIndex:playState.current,selected:idx,correct:correct});
  showExpAfterAnswer(correct,q);
}
function answerFill(){
  if(playState.answered)return;
  playState.answered=true;
  const q=playState.questions[playState.current];
  const input=document.getElementById('fill-input').value.trim();
  const correct=q.options&&q.options.some(opt=>opt.trim().toLowerCase()===input.toLowerCase());
  const optsEl=document.getElementById('opts-list');
  optsEl.innerHTML='<div style="padding:14px;border-radius:var(--rs);background:'+(correct?'rgba(76,175,80,.12)':'rgba(244,67,54,.12)')+';text-align:center;font-size:15px;font-weight:600">'+(correct?'✅ Correct!':'❌ Incorrect')+'<br><span style="font-weight:400;font-size:13.5px;color:var(--muted)">Correct answer: '+esc(q.options?.[0]||'')+'</span></div>';
  if(correct){playState.score++;playState.streak++;if(playState.mode==='practice')playState.mastered.add(playState.current)}
  else{playState.streak=0;if(playState.mode==='practice')playState.wrong.push(playState.current)}
  if(playState.mode==='adaptive'){
    if(correct&&playState.streak>=2)playState.adaptiveLevel=Math.min(10,playState.adaptiveLevel+1);
    else if(!correct)playState.adaptiveLevel=Math.max(1,playState.adaptiveLevel-1);
    if(!correct)playState.wrong.push(playState.current);
  }
  playState.answers.push({questionIndex:playState.current,selected:input,correct:correct});
  showExpAfterAnswer(correct,q);
}

function toggleMS(idx){
  if(playState.answered)return;
  const ps=playState;
  if(!ps.msSelected)ps.msSelected=new Set();
  if(ps.msSelected.has(idx))ps.msSelected.delete(idx);else ps.msSelected.add(idx);
  document.querySelectorAll('.opt-btn').forEach((btn,i)=>{
    btn.classList.toggle('selected',ps.msSelected.has(i));
  });
}

function answerMS(){
  if(playState.answered)return;
  playState.answered=true;
  const q=playState.questions[playState.current];
  const correctIndices=(q.correct||'').split(',').map(Number).filter(n=>!isNaN(n));
  const sel=playState.msSelected||new Set();
  const correct=correctIndices.length===sel.size&&correctIndices.every(i=>sel.has(i));
  document.querySelectorAll('.opt-btn').forEach((btn,i)=>{
    btn.disabled=true;
    if(correctIndices.includes(i))btn.classList.add('correct');
    else if(sel.has(i)&&!correctIndices.includes(i))btn.classList.add('wrong');
  });
  if(correct){playState.score++;playState.streak++;if(playState.mode==='practice')playState.mastered.add(playState.current)}
  else{playState.streak=0;if(playState.mode==='practice')playState.wrong.push(playState.current)}
  if(playState.mode==='adaptive'){
    if(correct&&playState.streak>=2)playState.adaptiveLevel=Math.min(10,playState.adaptiveLevel+1);
    else if(!correct)playState.adaptiveLevel=Math.max(1,playState.adaptiveLevel-1);
    if(!correct)playState.wrong.push(playState.current);
  }
  playState.answers.push({questionIndex:playState.current,selected:[...sel],correct:correct});
  showExpAfterAnswer(correct,q);
}

function showExpAfterAnswer(correct,q){
  if(playState.mode!=='test'){
    document.getElementById('exp-area').innerHTML=`
      <div class="explanation">
        <div class="exp-label">${correct?'✅ Correct!':'❌ Incorrect'}</div>
        ${q.explanation?`<div class="exp-text">${esc(q.explanation)}</div>`:''}
      </div>`;
  }
  document.getElementById('next-btn').style.display='flex';
  if(playState.mode==='practice'){
    document.getElementById('mastery-fill').style.width=Math.round((playState.mastered.size/currentQuiz.questions.length)*100)+'%';
    document.getElementById('streak-el').textContent=`🔥 ${playState.streak} streak`;
  }
  if(playState.mode==='adaptive'){
    const p=Math.min(playState.adaptiveLevel/10*100,100);
    document.getElementById('mastery-fill').style.width=p+'%';
    const labels={1:'🟢 Easy',2:'🟢 Easy',3:'🟢 Easy',4:'🟡 Medium',5:'🟡 Medium',6:'🟡 Medium',7:'🟠 Hard',8:'🟠 Hard',9:'🔴 Expert',10:'🔴 Expert'};
    document.getElementById('streak-el').textContent='🎯 '+labels[playState.adaptiveLevel]||'🎯 Level '+playState.adaptiveLevel+'/10';
  }
}

function nextQ(){
  playState.current++;
  if(playState.current>=playState.questions.length){
    if(playState.mode==='practice'&&playState.wrong.length){
      playState.questions=playState.wrong.map(i=>currentQuiz.questions[i]);
      playState.wrong=[];playState.current=0;
      toast('🔁 Reviewing '+playState.questions.length+' wrong answer(s)');
    }else if(playState.mode==='adaptive'&&playState.wrong.length){
      playState.questions=shuffle(playState.wrong.map(i=>currentQuiz.questions[i]));
      playState.wrong=[];playState.current=0;
      toast('🧠 Adaptive review: '+playState.questions.length+' question(s)');
    }else{endPlay();return}
  }
  renderQ();
}
function endPlay(){
  if(playState.timer)clearInterval(playState.timer);
  const totalQ=playState.questions.length||1;
  const pct=Math.round((playState.score/totalQ)*100);
  const wrong=totalQ-playState.score;
  const scores=DB.get('scores')||[];
  scores.push(pct);DB.set('scores',scores.slice(-20));
  // Save detailed attempt
  const attempt={quizId:currentQuiz.id,quizTitle:currentQuiz.title,
    score:playState.score,total:totalQ,percentage:pct,mode:playState.mode,
    date:Date.now(),elapsed:playState.elapsed};
  const a=DB.get('attempts')||[];a.push(attempt);DB.set('attempts',a.slice(-100));
  document.getElementById('play-q-screen').style.display='none';
  document.getElementById('play-res-screen').style.display='block';
  document.getElementById('res-pct').textContent=pct+'%';
  document.getElementById('rc-correct').textContent=playState.score;
  document.getElementById('rc-wrong').textContent=wrong;
  document.getElementById('rc-time').textContent=playState.elapsed+'s';
  const reviewBtn=document.getElementById('review-missed-btn');
  if(reviewBtn){
    const wrongCount = playState.wrong ? playState.wrong.length : wrong;
    if(wrongCount > 0){
      reviewBtn.style.display='inline-flex';
      reviewBtn.textContent='🔥 Review Missed ('+wrongCount+')';
    }else{
      reviewBtn.style.display='none';
    }
  }
  const title=pct>=90?'🏆 Excellent!':pct>=70?'🎉 Well done!':pct>=50?'📚 Keep going!':'💪 Keep practicing!';
  const sub=pct>=90?'You crushed it!':pct>=70?`Solid — ${pct}%!`:pct>=50?`${pct}% — almost there!`:`${pct}% — review and retry!`;
  document.getElementById('res-title').textContent=title;
  document.getElementById('res-sub').textContent=sub;
  setTimeout(()=>{const c=document.getElementById('res-circle');c.style.strokeDashoffset=427.26-(pct/100)*427.26},200);
  document.getElementById('prog-fill').style.width='100%';
  DB.sync();
}
function restartPlay(){if(currentQuiz)startPlay(playState.mode)}
function exitPlay(){
  if(playState.timer)clearInterval(playState.timer);
  if(currentQuiz){nav('detail',true);history.replaceState({},'',getQuizShareUrl(currentQuiz.id))}
  else nav('home');
}

/* ═══════════════════════════════════════════════════════
   SETTINGS
═══════════════════════════════════════════════════════ */
function loadSettings(){
  if(currentUser){
    document.getElementById('s-name').value=currentUser.displayName||'';
    document.getElementById('s-user').value=currentUser.username||'';
    document.getElementById('s-email').value=currentUser.email||'';
    loadOAuthSettings();
  }
  document.getElementById('dark-toggle').checked=document.documentElement.getAttribute('data-theme')!=='light';
}
async function saveProfile(){
  if(!currentUser){openModal('modal-login');return}
  const name=document.getElementById('s-name').value.trim();
  const user=currentUser.username;
  if(!user){toast('⚠️ Username required','warn');return}
  const email=document.getElementById('s-email').value.trim();
  currentUser={...currentUser,displayName:name||user,email};
  DB.set('user',currentUser);updateNav();toast('✅ Saved!');
  try{
    await fetch('/api/auth/update-profile',{method:'POST',headers:authHeaders({'Content-Type':'application/json'}),
      body:JSON.stringify({email,displayName:name||user})});
  }catch{}
}
function toggleTheme(cb){
  document.documentElement.setAttribute('data-theme',cb.checked?'':'light');
  DB.set('theme',cb.checked?'dark':'light');
}
function clearAllData(){
  confirm2('Clear All Data','Wipes all local quizzes and settings. This cannot be undone.',()=>{
    localStorage.clear();currentUser=null;updateNav();toast('🗑 Cleared');nav('home');
  });
}
async function changePassword(){
  const cur=document.getElementById('s-cur-pass').value;
  const nw=document.getElementById('s-new-pass').value;
  const status=document.getElementById('pw-status');
  if(!currentUser){openModal('modal-login');return}
  if(!cur||!nw){status.textContent='⚠️ Fill both fields';status.style.color='#ff8888';return}
  if(nw.length<8){status.textContent='⚠️ Min 8 characters';status.style.color='#ff8888';return}
  try{
    const r=await fetch('/api/auth/change-password',{method:'POST',headers:authHeaders({'Content-Type':'application/json'}),
      body:JSON.stringify({username:currentUser.username,currentPassword:cur,newPassword:nw})});
    const d=await r.json();
    if(!r.ok){status.textContent='⚠️ '+(d.detail||'Failed');status.style.color='#ff8888';return}
    status.textContent='✅ Password updated!';status.style.color='#7eda96';
    document.getElementById('s-cur-pass').value='';document.getElementById('s-new-pass').value='';
    setTimeout(()=>{status.textContent=''},3000);
  }catch{status.textContent='⚠️ Network error';status.style.color='#ff8888'}
}
async function dangerDeleteAccount(){
  if(!currentUser){openModal('modal-login');return}
  // Step 1
  if(!await confirmAsync('☠️ Confirm Account Deletion','Are you SURE you want to delete your account? This is IRREVERSIBLE.'))return;
  // Step 2 - ask for typed confirmation
  var typed=prompt('☠️ STEP 2: Type "DELETE" (all caps) to proceed:');
  if(typed!=='DELETE'){toast('❌ Cancelled — did not type DELETE');return}
  // Step 3 - password verification
  if(!currentUser)return;
  var pw=prompt('☠️ FINAL STEP: Enter your password to confirm deletion:');
  if(pw===null||!pw.trim()){toast('❌ Cancelled');return}
  try{
    const r=await fetch('/api/auth/delete-account',{method:'POST',headers:authHeaders({'Content-Type':'application/json'}),
      body:JSON.stringify({username:currentUser.username,password:pw})});
    if(!r.ok){const e=await r.json().catch(()=>({}));toast('⚠️ '+(e.detail||'Failed'),'warn');return}
    toast('💔 Account deleted');
    localStorage.clear();
    currentUser=null;
    updateNav();
    nav('home');
  }catch{toast('⚠️ Network error','warn')}
}
function dangerClearStat(type){
  if(!currentUser)return;
  const labels={attempts:'📊 attempts history',scores:'📈 scores',activity:'📋 activity',all:'ALL stats'};
  confirm2('Clear '+labels[type]||type,'This removes '+labels[type]+' from your local data and cloud. This cannot be undone.',()=>{
    if(type==='all'){localStorage.removeItem('qf3_attempts');localStorage.removeItem('qf3_scores');localStorage.removeItem('qf3_activity')}
    else{localStorage.removeItem('qf3_'+type)}
    DB.sync();
    toast('🗑 Cleared '+labels[type]||type);
    if(activeView==='dashboard')loadDashboard();
  });
}

/* ═══════════════════════════════════════════════════════
   ADMIN
═══════════════════════════════════════════════════════ */
let adminSelectedUser = null;
let adminImpersonating = null;

function loadAdminPanel(){
  if(!currentUser){openModal('modal-login');return}
  adminSelectedUser = null;
  document.getElementById('admin-quiz-section').style.display='none';
  const list=document.getElementById('admin-user-list');
  list.innerHTML='<div class="pulse" style="display:inline-block;margin-right:9px"></div>Loading...';
  fetch('/api/admin/users?username='+encodeURIComponent(currentUser.username),{headers:authHeaders()})
    .then(r=>{if(!r.ok)throw new Error('Not authorized');return r.json()})
    .then(d=>{
      document.getElementById('admin-user-count').textContent='('+d.users.length+')';
      list.innerHTML=d.users.map(u=>{
        const isSelf=u.username===currentUser.username;
        return '<div class="admin-user-row">'+
          '<div class="admin-user-info">'+
            '<div class="admin-user-name">'+(u.displayName||u.username)+' '+
              (u.isAdmin?'<span class="admin-badge">Admin</span>':'')+
              (isSelf?'<span class="admin-badge" style="background:rgba(100,180,255,.12);color:#64b4ff">You</span>':'')+
            '</div>'+
            '<div class="admin-user-meta">@'+u.username+' · '+u.quizCount+' quizzes'+
              (u.email?' · '+u.email:'')+
              ' · joined '+new Date(u.joinedAt*1000||Date.now()).toLocaleDateString()+
            '</div>'+
          '</div>'+
          '<div class="admin-actions">'+
            (!isSelf?'<button class="btn btn-ghost btn-sm" onclick="adminStartImpersonating(\''+u.username+'\')" title="View dashboard as this user">👁 View As</button>':'')+
            (u.quizCount>0?'<button class="btn btn-ghost btn-sm" onclick="adminShowQuizzes(\''+u.username+'\',\''+(u.displayName||u.username)+'\')">📋 Quizzes</button>':'')+
            (!u.isAdmin&&!isSelf?'<button class="btn btn-ghost btn-sm admin-badge" onclick="adminToggleAdmin(\''+u.username+'\')">👑 Toggle Admin</button>':'')+
            (!u.isAdmin&&!isSelf?'<button class="btn btn-danger btn-sm" onclick="adminDeleteUser(\''+u.username+'\')">🗑 Delete</button>':'')+
          '</div>'+
        '</div>'
      }).join('');
    })
    .catch(e=>{list.innerHTML='<span style="color:#ff8888">'+e.message+'</span>'});
}

function adminShowQuizzes(username,displayName){
  adminSelectedUser=username;
  document.getElementById('admin-quiz-header').textContent='Quizzes by '+displayName+' (@'+username+')';
  const list=document.getElementById('admin-quiz-list');
  list.innerHTML='<div class="pulse" style="display:inline-block;margin-right:9px"></div>Loading...';
  document.getElementById('admin-quiz-section').style.display='block';
  // We already have the quizzes from the user list, but let's fetch fresh
  fetch('/api/users/'+encodeURIComponent(username))
    .then(r=>r.ok?r.json():null)
    .then(d=>{
      const quizzes=d&&d.storage&&d.storage.quizzes?d.storage.quizzes:[];
      if(!quizzes.length){
        list.innerHTML='<span style="color:var(--muted);font-size:13px">No quizzes found</span>';
        return
      }
      list.innerHTML=quizzes.map(q=>{
        const qid=q.id||'';
        const title=q.title||'Untitled';
        const count=q.questions?q.questions.length:0;
        const pub=q.public?'🌍 Public':'🔒 Private';
        return '<div class="admin-q-row">'+
          '<div class="admin-user-info">'+
            '<div class="admin-user-name">'+title+'</div>'+
            '<div class="admin-user-meta">'+count+' questions · '+pub+'</div>'+
          '</div>'+
          '<div class="admin-actions">'+
            '<button class="btn btn-ghost btn-sm" onclick="adminDeleteQuiz(\''+username+'\',\''+qid+'\',this)">🗑 Delete</button>'+
          '</div>'+
        '</div>'
      }).join('');
    })
    .catch(()=>{list.innerHTML='<span style="color:#ff8888">Error loading quizzes</span>'});
}

function adminCloseQuizList(){
  adminSelectedUser=null;
  document.getElementById('admin-quiz-section').style.display='none';
}

async function adminDeleteQuizFromDetail(){
  if(!currentQuiz||!currentUser||!currentUser.isAdmin)return;
  const author=currentQuiz.author||'';
  const qid=currentQuiz.id||'';
  if(!author||!qid){toast('⚠️ Cannot delete — missing author or ID','warn');return}
  if(!await confirmAsync('Delete Quiz','Delete "'+currentQuiz.title+'" by @'+author+'? This cannot be undone.'))return;
  let ok=true;
  try{
    const r=await fetch('/api/admin/delete-quiz',{method:'POST',headers:authHeaders({'Content-Type':'application/json'}),
      body:JSON.stringify({admin:currentUser.username,username:author,quizId:qid})});
    if(!r.ok){ok=false;const e=await r.json().catch(()=>({}));toast('⚠️ '+(e.detail||'Failed')+' — removed from view anyway','warn')}
  }catch{ok=false;toast('⚠️ Network error — removed from view anyway','warn')}
  adminRemoveQuizFromUI(qid);
  nav('explore');
  if(ok)toast('✅ Quiz deleted');
}

async function adminDeleteUser(username){
  if(!await confirmAsync('Delete User','Delete user @'+username+' and all their data? This cannot be undone.'))return;
  try{
    const r=await fetch('/api/admin/delete-user',{method:'POST',headers:authHeaders({'Content-Type':'application/json'}),
      body:JSON.stringify({admin:currentUser.username,username})});
    if(!r.ok){const e=await r.json().catch(()=>({}));toast('⚠️ '+(e.detail||'Failed'),'warn');return}
    toast('✅ Deleted '+username);loadAdminPanel();
  }catch{toast('⚠️ Network error','warn')}
}

function adminRemoveQuizFromUI(qid){
  const quizzes=JSON.parse(localStorage.getItem('qf3_quizzes')||'[]');
  localStorage.setItem('qf3_quizzes',JSON.stringify(quizzes.filter(q=>q.id!==qid)));
  exploreAll=exploreAll.filter(q=>q.id!==qid);
}

async function adminDeleteQuizFromExplore(qid,author){
  if(!await confirmAsync('Delete Quiz','Delete this quiz by @'+author+'? This cannot be undone.'))return;
  let ok=true;
  try{
    const r=await fetch('/api/admin/delete-quiz',{method:'POST',headers:authHeaders({'Content-Type':'application/json'}),
      body:JSON.stringify({admin:currentUser.username,username:author,quizId:qid})});
    if(!r.ok){ok=false;const e=await r.json().catch(()=>({}));toast('⚠️ '+(e.detail||'Failed')+' — removed from view anyway','warn')}
  }catch{ok=false;toast('⚠️ Network error — removed from view anyway','warn')}
  adminRemoveQuizFromUI(qid);
  renderExplore();
  if(ok)toast('✅ Quiz deleted');
}

async function adminDeleteQuiz(username,qid,btn){
  if(!await confirmAsync('Delete Quiz','Delete this quiz by @'+username+'? This cannot be undone.'))return;
  btn.disabled=true;
  let ok=true;
  try{
    const r=await fetch('/api/admin/delete-quiz',{method:'POST',headers:authHeaders({'Content-Type':'application/json'}),
      body:JSON.stringify({admin:currentUser.username,username,quizId:qid})});
    if(!r.ok){ok=false;const e=await r.json().catch(()=>({}));toast('⚠️ '+(e.detail||'Failed')+' — removed from view anyway','warn')}
  }catch{ok=false;toast('⚠️ Network error — removed from view anyway','warn')}
  adminRemoveQuizFromUI(qid);
  adminShowQuizzes(adminSelectedUser,'');
  btn.disabled=false;
  if(ok)toast('✅ Quiz deleted');
}

async function adminToggleAdmin(username){
  try{
    const r=await fetch('/api/admin/toggle-admin',{method:'POST',headers:authHeaders({'Content-Type':'application/json'}),
      body:JSON.stringify({admin:currentUser.username,username})});
    if(!r.ok){const e=await r.json().catch(()=>({}));toast('⚠️ '+(e.detail||'Failed'),'warn');return}
    const d=await r.json();toast(d.message);loadAdminPanel();
  }catch{toast('⚠️ Network error','warn')}
}

function confirmAsync(title,msg){
  return new Promise(resolve=>{confirm2(title,msg,()=>resolve(true),()=>resolve(false))});
}

async function adminStartImpersonating(username){
  if(!currentUser||!currentUser.isAdmin)return;
  try{
    const r=await fetch('/api/users/'+encodeURIComponent(username));
    if(!r.ok){toast('⚠️ Cannot load user','warn');return}
    const data=await r.json();
    if(data&&data.storage){
      adminImpersonating=username;
      // Use localStorage directly to NOT trigger cloud sync (avoids overwriting admin's data)
      localStorage.setItem('qf3_quizzes',JSON.stringify(data.storage.quizzes||[]));
      localStorage.setItem('qf3_attempts',JSON.stringify(data.storage.attempts||[]));
      localStorage.setItem('qf3_scores',JSON.stringify(data.storage.scores||[]));
      localStorage.setItem('qf3_activity',JSON.stringify(data.storage.activity||[]));
      localStorage.setItem('qf3_progress',JSON.stringify(data.storage.progress||[]));
      localStorage.setItem('qf3_likes',JSON.stringify(data.storage.likes||[]));
      nav('dashboard');
      toast('🔍 Viewing as @'+username);
    }
  }catch{toast('⚠️ Error','warn')}
}

function adminStopImpersonating(){
  adminImpersonating=null;
  nav('admin');
  // Reload admin's own data using localStorage directly (avoid sync loop)
  if(currentUser&&currentUser.username){
    fetch('/api/users/'+encodeURIComponent(currentUser.username)).then(r=>r.ok?r.json():null).then(data=>{
      if(data&&data.storage){
        localStorage.setItem('qf3_quizzes',JSON.stringify(data.storage.quizzes||[]));
        localStorage.setItem('qf3_attempts',JSON.stringify(data.storage.attempts||[]));
        localStorage.setItem('qf3_scores',JSON.stringify(data.storage.scores||[]));
        localStorage.setItem('qf3_activity',JSON.stringify(data.storage.activity||[]));
        localStorage.setItem('qf3_progress',JSON.stringify(data.storage.progress||[]));
        localStorage.setItem('qf3_likes',JSON.stringify(data.storage.likes||[]));
      }
    }).catch(()=>{});
  }
  toast('👋 Returned to admin view');
}

async function adminDeleteQuizFromDash(qid){
  if(!await confirmAsync('Admin Delete Quiz','Delete this quiz? Cannot be undone.'))return;
  let ok=true;
  try{
    const r=await fetch('/api/admin/delete-quiz',{method:'POST',headers:authHeaders({'Content-Type':'application/json'}),
      body:JSON.stringify({admin:currentUser.username,username:adminImpersonating,quizId:qid})});
    if(!r.ok){ok=false;const e=await r.json().catch(()=>({}));toast('⚠️ '+(e.detail||'Failed')+' — removed from view anyway','warn')}
  }catch{ok=false;toast('⚠️ Network error — removed from view anyway','warn')}
  adminRemoveQuizFromUI(qid);
  loadDashboard();
  if(ok)toast('✅ Quiz deleted');
}

/* ═══════════════════════════════════════════════════════
   DROPDOWNS
═══════════════════════════════════════════════════════ */
function toggleDD(id){
  const tr=document.getElementById('dd-'+id)||document.querySelector(`[onclick*="toggleDD('${id}')"]`);
  const mn=document.getElementById('dm-'+id);if(!mn)return;
  const open=mn.classList.contains('open');
  closeAllDD();
  if(!open){mn.classList.add('open');if(tr)tr.classList.add('open')}
}
function selDD(id,value){
  ddVals[id]=value;
  const v=document.getElementById('dd-'+id+'-v');if(v)v.textContent=value;
  const mn=document.getElementById('dm-'+id);
  if(mn)mn.querySelectorAll('.dd-opt').forEach(o=>o.classList.toggle('sel',o.textContent.includes(value)));
  closeAllDD();
}
function closeAllDD(){
  document.querySelectorAll('.dd-menu').forEach(m=>m.classList.remove('open'));
  document.querySelectorAll('.dd-trigger').forEach(t=>t.classList.remove('open'));
}
document.addEventListener('click',e=>{if(!e.target.closest('.dd-wrap'))closeAllDD()});

/* ═══════════════════════════════════════════════════════
   TABS
═══════════════════════════════════════════════════════ */
function switchTab(tab,btn){
  document.querySelectorAll('#create-tabs .tab-btn').forEach(b=>b.classList.remove('active'));
  btn.classList.add('active');
  ['manual','ai','import'].forEach(p=>document.getElementById('tab-'+p).classList.remove('active'));
  document.getElementById('tab-'+tab).classList.add('active');
}

/* ═══════════════════════════════════════════════════════
   MODALS
═══════════════════════════════════════════════════════ */
function openModal(id){document.getElementById(id).classList.add('open')}
function closeModal(id){document.getElementById(id).classList.remove('open')}
function confirm2(title,body,cb,cancelCb){
  document.getElementById('conf-title').textContent=title;
  document.getElementById('conf-body').textContent=body;
  document.getElementById('conf-ok').onclick=()=>{cb&&cb();closeModal('modal-confirm')};
  document.getElementById('conf-cancel').onclick=()=>{cancelCb&&cancelCb();closeModal('modal-confirm')};
  openModal('modal-confirm');
}
document.querySelectorAll('.modal-ov').forEach(m=>m.addEventListener('click',e=>{if(e.target===m)closeModal(m.id)}));

/* ═══════════════════════════════════════════════════════
   TOAST
═══════════════════════════════════════════════════════ */
function toast(msg,type='success'){
  const icons={success:'✅',warn:'⚠️',error:'❌',info:'ℹ️'};
  const c=document.getElementById('toasts');
  const el=document.createElement('div');el.className='toast';
  el.innerHTML=`<span style="font-size:17px">${icons[type]||'💬'}</span><span>${msg}</span>`;
  c.appendChild(el);
  setTimeout(()=>{el.classList.add('out');setTimeout(()=>el.remove(),300)},3000);
}

/* ═══════════════════════════════════════════════════════
   MISC
═══════════════════════════════════════════════════════ */
function addActivity(type,text){
  const a=DB.get('activity')||[];
  a.push({type,text,ts:Date.now()});DB.set('activity',a.slice(-20));
}
function toggleMenu(){document.getElementById('nav-links').classList.toggle('open')}
function closeMenu(){document.getElementById('nav-links').classList.remove('open')}
function esc(s){return String(s||'').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;')}

function getCategoryEmoji(cat){
  const map={science:'🔬',history:'📜',tech:'💻',language:'🌍',maths:'📐',general:'🎯',geography:'🗺',art:'🎨',music:'🎵',sports:'🏅',business:'💼',medicine:'🩺',programming:'⌨️',literature:'📚',economics:'📈',politics:'🏛'};
  return map[String(cat||'general').toLowerCase()]||'📚';
}

function setCustomCount(){
  document.getElementById('custom-count-wrap').style.display='block';
  document.getElementById('custom-count-input').focus();
}
function applyCustomCount(){
  const input=document.getElementById('custom-count-input');
  const n=parseInt(input.value,10);
  if(isNaN(n)||n<1||n>100){toast('⚠️ Enter between 1-100','warn');return}
  selCount(n);
  document.getElementById('custom-count-wrap').style.display='none';
  input.value='';
}
function selCount(n){
  document.querySelectorAll('#count-bar .count-btn').forEach(b=>b.classList.remove('active'));
  var btn=document.querySelector(`#count-bar .count-btn[data-c="${n}"]`);
  if(btn)btn.classList.add('active');
  else{document.getElementById('count-custom-btn').classList.add('active')}
  ddVals.count=String(n);
}

function setOtherCategory(){
  const cat=prompt('✏️ Enter custom category name:');
  if(cat&&cat.trim()){selDD('cat',cat.trim());toast('Custom category: '+cat.trim(),'info')}
}

function getQuizShareUrl(id){
  return window.location.origin + '/quiz/' + (id||currentQuiz?.id||'');
}

async function shareQuiz(){
  if(!currentQuiz)return;
  const url=getQuizShareUrl(currentQuiz.id);
  try{await navigator.clipboard.writeText(url);toast('Share link copied')}
  catch{toast(url,'info')}
}

function enhanceCreateControls(){
  const addOption=(menuId,ddKey,value)=>{
    const menu=document.getElementById(menuId);
    if(!menu||menu.querySelector(`[data-value="${value}"]`))return;
    const div=document.createElement('div');
    div.className='dd-opt';
    div.dataset.value=value;
    div.textContent=value;
    div.onclick=()=>selDD(ddKey,value);
    menu.appendChild(div);
  };
  ['Scenario-Based','Fill in the Blank','Definition Match','Exam-Style','Multiple Select'].forEach(v=>addOption('dm-type','type',v));
  ['Critical Thinking','Problem Solving','Recall','Analysis','Examples','Exam Prep'].forEach(v=>addOption('dm-focus','focus',v));
  ['Encouraging','Exam-Style','Playful','Concise','Detailed','Professional'].forEach(v=>addOption('dm-tone','tone',v));
}

function quizCardHTML(q){
  q=normalizeQuiz(q);
  const em=getCategoryEmoji(q.category);
  const isAdmin=currentUser&&currentUser.isAdmin;
  return`<div class="quiz-card" onclick="openDetail('${q.id}')">
    <div class="quiz-banner"></div>
    <div class="quiz-body">
      <div class="quiz-meta"><span class="badge badge-gold">${em} ${q.category||'General'}</span><span class="badge badge-${q.difficulty==='Easy'?'green':q.difficulty==='Hard'?'red':'gold'}">${q.difficulty||'Mixed'}</span></div>
      <div class="quiz-title">${esc(q.title)}</div>
      <div class="quiz-desc">${esc((q.desc||'').slice(0,90))}${(q.desc||'').length>90?'...':''}</div>
      <div class="quiz-foot">
        <div class="quiz-author"><div class="avatar" style="width:19px;height:19px;font-size:9px;border-radius:5px">${(q.author||'A')[0].toUpperCase()}</div>${esc(q.author||'Anonymous')}</div>
        <div class="quiz-stats"><span class="qstat">▶ ${(q.plays||0).toLocaleString()}</span><span class="qstat">❤ ${(q.likes||0).toLocaleString()}</span><span class="qstat">${(q.questions||[]).length}Q</span></div>
      </div>`+
      (isAdmin?`<div style="padding:8px 0 0;display:flex;gap:6px;justify-content:flex-end;border-top:1px solid var(--border);margin-top:8px">
        <button class="btn btn-danger btn-sm" onclick="event.stopPropagation();adminDeleteQuizFromExplore('${q.id}','${q.author||''}')" style="font-size:11px">🗑 Delete</button>
      </div>`:'')+
    `</div>
  </div>`;
}

function loadDashboard(){
  if(!currentUser){openModal('modal-login');return}
  const u=adminImpersonating||currentUser;
  const isImpersonating=adminImpersonating!==null;
  const displayName=typeof u==='string'?u:(u.displayName||u.username);
  const username=typeof u==='string'?u:u.username;
  // Show/hide impersonation banner
  let banner=document.getElementById('impersonate-banner');
  if(isImpersonating){
    if(!banner){
      banner=document.createElement('div');
      banner.id='impersonate-banner';
      banner.style.cssText='background:rgba(220,80,80,.15);border:1px solid rgba(220,80,80,.3);border-radius:var(--r);padding:12px 18px;margin-bottom:18px;display:flex;align-items:center;justify-content:space-between;gap:11px;font-size:13px';
      document.querySelector('#view-dashboard .dash-hero')?.after(banner);
    }
    banner.innerHTML='<span>🔍 Viewing dashboard as <strong>@'+username+'</strong> (admin impersonation)</span><button class="btn btn-ghost btn-sm" onclick="adminStopImpersonating()">Exit</button>';
    banner.style.display='flex';
    // Re-fetch fresh data when impersonating
    fetch('/api/users/'+encodeURIComponent(username)).then(r=>r.ok?r.json():null).then(data=>{
      if(data&&data.storage){
        localStorage.setItem('qf3_quizzes',JSON.stringify(data.storage.quizzes||[]));
        localStorage.setItem('qf3_attempts',JSON.stringify(data.storage.attempts||[]));
        localStorage.setItem('qf3_scores',JSON.stringify(data.storage.scores||[]));
        localStorage.setItem('qf3_activity',JSON.stringify(data.storage.activity||[]));
        localStorage.setItem('qf3_progress',JSON.stringify(data.storage.progress||[]));
        localStorage.setItem('qf3_likes',JSON.stringify(data.storage.likes||[]));
      }
      _renderDash(username,true);
    }).catch(()=>_renderDash(username,true));
    return;
  }else if(banner){banner.style.display='none'}
  _renderDash(username, false);
}

function _renderDash(username, isImpersonating){
  const displayName=username; // non-impersonation sets this via the DOM separately via updateNav
  // For non-impersonation, update display name from currentUser
  if(!isImpersonating&&currentUser){
    document.getElementById('dash-av').textContent=(currentUser.displayName||currentUser.username)[0].toUpperCase();
    document.getElementById('dash-name').textContent=currentUser.displayName||currentUser.username;
  }else{
    document.getElementById('dash-av').textContent=username[0].toUpperCase();
    document.getElementById('dash-name').textContent=username;
  }
  document.getElementById('dash-user').textContent='@'+username;
  const quizzes=(DB.get('quizzes')||[]).map(normalizeQuiz).filter(q=>q.author===username);
  const plays=quizzes.reduce((a,q)=>a+(q.plays||0),0);
  const likes=quizzes.reduce((a,q)=>a+(q.likes||0),0);
  const scores=DB.get('scores')||[];
  const avg=scores.length?Math.round(scores.slice(-10).reduce((a,s)=>a+s,0)/Math.min(scores.length,10))+'%':'-';
  animN('ds-cr',quizzes.length);animN('ds-pl',plays);animN('ds-li',likes);
  document.getElementById('ds-sc').textContent=avg;
  const ql=document.getElementById('my-q-list');
  ql.innerHTML=quizzes.length?quizzes.map(q=>`
    <div class="dash-row">
      <div class="dash-row-icon">📝</div>
      <div class="dash-row-info" onclick="openDetail('${q.id}')">
        <div class="dash-row-name">${esc(q.title)}</div>
        <div class="dash-row-meta">${(q.questions||[]).length}Q · ${q.public?'Public':'Draft'} · ${q.plays||0} plays</div>
      </div>
      <div style="display:flex;gap:6px;flex-shrink:0">
        ${isImpersonating?'':`<button class="btn btn-ghost btn-icon btn-sm" onclick="editQuiz('${q.id}')" title="Edit">Edit</button>
        <button class="btn btn-ghost btn-icon btn-sm" onclick="deleteQuiz('${q.id}')" title="Delete">Delete</button>`}
        ${isImpersonating?`<button class="btn btn-danger btn-sm" onclick="adminDeleteQuizFromDash('${q.id}')" style="font-size:11px">🗑 Admin Delete</button>`:''}
      </div>
    </div>`).join(''):'<p style="color:var(--dim);font-size:13.5px;padding:14px 0">No quizzes yet.</p>';
  renderStats();
}
function renderStats(){
  const attempts=DB.get('attempts')||[];
  document.getElementById('st-total').textContent=attempts.length;
  if(!attempts.length){document.getElementById('st-avg').textContent='—';document.getElementById('st-best').textContent='—';document.getElementById('st-worst').textContent='—';document.getElementById('stats-chart').innerHTML='<p style="color:var(--dim);font-size:13px;width:100%">No stats yet — play a quiz to see results.</p>';document.getElementById('stats-list').innerHTML='';return}
  const pcts=attempts.map(a=>a.percentage);
  document.getElementById('st-avg').textContent=Math.round(pcts.reduce((a,b)=>a+b,0)/pcts.length)+'%';
  document.getElementById('st-best').textContent=Math.max(...pcts)+'%';
  document.getElementById('st-worst').textContent=Math.min(...pcts)+'%';
  const chart=document.getElementById('stats-chart');
  const recent=attempts.slice(-20);
  const maxPct=Math.max(...recent.map(a=>a.percentage),100);
  chart.innerHTML=recent.map(a=>{
    const h=Math.max(4,Math.round((a.percentage/maxPct)*70));
    const color=a.percentage>=80?'#7eda96':a.percentage>=60?'var(--gold)':'#ff8888';
    return`<div style="flex:1;display:flex;flex-direction:column;align-items:center;gap:3px"><div style="width:100%;height:${h}px;background:${color};border-radius:3px;min-width:8px;transition:height .4s" title="${a.percentage}%"></div><span style="font-size:8px;color:var(--dim);font-family:var(--mono)">${new Date(a.date).toLocaleDateString().slice(0,5)}</span></div>`
  }).join('');
  const list=document.getElementById('stats-list');
  list.innerHTML='<div style="font-size:12px;font-weight:700;color:var(--muted);margin-bottom:7px;text-transform:uppercase;letter-spacing:.05em">Recent Results</div>'+
    [...attempts].reverse().slice(0,15).map(a=>`
    <div style="display:flex;align-items:center;gap:11px;padding:8px 0;border-bottom:1px solid var(--border);font-size:13px">
      <span style="font-family:var(--mono);font-weight:600;color:${a.percentage>=80?'#7eda96':a.percentage>=60?'var(--gold)':'#ff8888'}">${a.percentage}%</span>
      <span style="flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(a.quizTitle)}</span>
      <span style="color:var(--dim);font-size:11px;font-family:var(--mono)">${a.score}/${a.total}</span>
      <span style="color:var(--dim);font-size:11px">${a.mode}</span>
    </div>`).join('');
}

function openDetail(id){
  const all=mergeQuizLists(DB.get('quizzes')||[],exploreAll);
  const found=all.find(q=>q.id===id);
  if(!found){toast('Not found','warn');return}
  currentQuiz=normalizeQuiz(found);
  document.getElementById('d-title').textContent=currentQuiz.title;
  document.getElementById('d-desc').textContent=currentQuiz.desc||'';
  document.getElementById('d-cat').textContent=currentQuiz.category||'General';
  document.getElementById('d-diff').textContent=currentQuiz.difficulty||'Mixed';
  document.getElementById('d-type').textContent=currentQuiz.type||'Mixed';
  document.getElementById('d-qc').textContent=(currentQuiz.questions||[]).length+' questions';
  document.getElementById('d-auth').textContent=currentQuiz.author||'Anonymous';
  document.getElementById('d-plays').textContent=(currentQuiz.plays||0).toLocaleString()+' plays';
  document.getElementById('d-likes').textContent=(currentQuiz.likes||0).toLocaleString();
  const tags=document.getElementById('d-tags');
  if(tags)tags.innerHTML=(currentQuiz.tags||[]).map(tag=>`<div class="chip"><span>#${esc(tag)}</span></div>`).join('');
  const fcDesc=document.getElementById('d-fc-desc');
  if(fcDesc){
    const due=srsDueCount(currentQuiz.id,currentQuiz.questions||[]);
    fcDesc.textContent=due?`${due} card(s) due · rate Again, Hard, Good, or Easy`:'Spaced repetition — all caught up';
  }
  document.getElementById('d-edit-btn').style.display=(currentUser&&currentUser.username===currentQuiz.author)?'flex':'none';
  document.getElementById('d-admin-del-btn').style.display=(currentUser&&currentUser.isAdmin)?'flex':'none';
  const qs=(currentQuiz.questions||[]).slice(0,3).map(normalizeQuestion);
  document.getElementById('d-preview').innerHTML=qs.length?qs.map((qu,i)=>`<div class="prev-q"><span class="prev-num">Q${i+1}</span><span>${esc(qu.q)}</span></div>`).join(''):'<p style="color:var(--muted);font-size:13.5px">No preview.</p>';
  nav('detail',true);
  history.replaceState({},'',getQuizShareUrl(currentQuiz.id));
}

async function loadExploreAndOpenSharedQuiz(){
  var pth=location.pathname.replace(/\/+$/,'');
  var m=pth.match(/^\/quiz\/(.+)/);
  if(!m)return false;
  var quizId=decodeURIComponent(m[1]);
  await loadExplore();
  openDetail(quizId);
  return true;
}

async function bootstrapSession(){
  if(currentUser&&currentUser.username)return;
  try{
    const r=await fetch('/api/me');
    if(!r.ok)return;
    const d=await r.json();
    if(!d.user||!d.user.username)return;
    currentUser={...d.user,joinedAt:d.user.joinedAt||Date.now()};
    localStorage.setItem('qf3_user',JSON.stringify(currentUser));
    updateNav();
    const r2=await fetch('/api/users/'+encodeURIComponent(currentUser.username));
    if(r2.ok){
      const d2=await r2.json();
      if(d2.storage)mergeCloudData(d2.storage);
      if(d2.user){
        currentUser={...currentUser,email:d2.user.email||'',avatarUrl:d2.user.avatarUrl||'',bio:d2.user.bio||'',isAdmin:!!d2.user.isAdmin};
        localStorage.setItem('qf3_user',JSON.stringify(currentUser));
        updateNav();
      }
    }
    if(activeView==='dashboard')loadDashboard();
  }catch{}
}

/* ═══════════════════════════════════════════════════════
   INIT
═══════════════════════════════════════════════════════ */
(function(){
  const theme=DB.get('theme')||'dark';
  if(theme==='light')document.documentElement.setAttribute('data-theme','light');
  updateNav();enhanceCreateControls();addQ();
  selectProvider('openrouter');
  loadOAuthProviders();
  selDD('diff','Mixed');
  selCount(10);
  const oauthError=new URLSearchParams(location.search).get('oauth_error');
  if(oauthError){
    toast('⚠️ '+oauthError,'warn');
    const clean=new URL(location.href);clean.searchParams.delete('oauth_error');
    history.replaceState({},'',clean.pathname+(clean.search||''));
  }
  // Path routing
  var pth = location.pathname.replace(/\/+$/,'') || '/';
  if(pth==='/login'){ openModal('modal-login'); }
  if(pth.startsWith('/quiz/')){ /* handled after data loads */ }
  else if(pth==='/'||pth==='/login'){ animateStats(); }
  else if(pth==='/tools'){ nav('tools', true); }
  else if(pth.startsWith('/tools/')){ openTool(decodeURIComponent(pth.slice(7)), true); }
  else {
    var viewName = pth.slice(1);
    if(document.getElementById('view-'+viewName)) nav(viewName, true);
    else animateStats();
  }
  window.addEventListener('popstate', function(){
    var p2 = location.pathname.replace(/\/+$/,'') || '/';
    if(p2.startsWith('/quiz/')){ loadExploreAndOpenSharedQuiz(); return; }
    if(p2==='/tools'){ nav('tools', true); return; }
    if(p2.startsWith('/tools/')){ openTool(decodeURIComponent(p2.slice(7)), true); return; }
    var v2 = p2==='/'?'home':p2.slice(1);
    if(document.getElementById('view-'+v2)) nav(v2, true);
  });
  if(currentUser&&currentUser.username){
    fetch('/api/users/'+encodeURIComponent(currentUser.username)).then(r=>r.ok?r.json():null).then(data=>{
      if(data&&data.storage){
        currentUser = {...currentUser, isAdmin: data.user&&data.user.isAdmin};
        mergeCloudData(data.storage);
        updateNav();
        if(activeView==='dashboard')loadDashboard();
      }
    }).catch(()=>{});
  }
  loadExploreAndOpenSharedQuiz();
  bootstrapSession();
  const resetToken=new URL(window.location.href).searchParams.get('reset_token')||new URL(window.location.href).searchParams.get('token');
  if(resetToken)showResetForm();
})();

/* ═══════════════════════════════════════════════════════
   TEXT-TO-SPEECH (Browser Web Speech API)
═══════════════════════════════════════════════════════ */
let currentSpeech = null;
function speakText(text){
  if(!window.speechSynthesis){ toast("⚠️ Speech not supported in this browser", "warn"); return; }
  if(speechSynthesis.speaking){ speechSynthesis.cancel(); }
  if(!text) return;
  const clean = text.replace(/[*_#[\]()]/g, " ").trim();
  const utter = new SpeechSynthesisUtterance(clean);
  utter.rate = 0.95;
  currentSpeech = utter;
  utter.onend = () => { currentSpeech = null; };
  utter.onerror = () => { currentSpeech = null; };
  speechSynthesis.speak(utter);
}

/* ═══════════════════════════════════════════════════════
   SPACED REPETITION (local, per quiz)
═══════════════════════════════════════════════════════ */
const SRS_DAY = 86400000;

function srsKey(q, i){
  const seed = (q.q || '') + '|' + (q.type || '') + '|' + i;
  let h = 5381;
  for(let n = 0; n < seed.length; n++) h = ((h << 5) + h + seed.charCodeAt(n)) | 0;
  return 'c' + Math.abs(h).toString(36);
}

function srsLoad(quizId){
  try{ return JSON.parse(localStorage.getItem('qf3_srs_' + quizId)) || {}; }
  catch{ return {}; }
}

function srsSave(quizId, data){
  try{ localStorage.setItem('qf3_srs_' + quizId, JSON.stringify(data)); }catch{}
}

function srsRate(quizId, key, rating){
  const data = srsLoad(quizId);
  const rec = data[key] || { ease: 2.5, interval: 0, reps: 0, lapses: 0, due: 0, last: 0 };
  const now = Date.now();

  if(rating === 0){
    rec.ease = Math.max(1.3, rec.ease - 0.2);
    rec.interval = 0;
    rec.lapses = (rec.lapses || 0) + 1;
    rec.due = now + 10 * 60000;
    rec.reps = 0;
  } else if(rating === 1){
    rec.ease = Math.max(1.3, rec.ease - 0.15);
    rec.interval = rec.reps ? Math.max(1, Math.round(rec.interval * 1.2)) : 1;
    rec.reps = (rec.reps || 0) + 1;
    rec.due = now + rec.interval * SRS_DAY;
  } else if(rating === 2){
    rec.interval = rec.reps ? Math.max(1, Math.round(rec.interval * rec.ease)) : 1;
    rec.reps = (rec.reps || 0) + 1;
    rec.due = now + rec.interval * SRS_DAY;
  } else {
    rec.ease = Math.min(3.2, rec.ease + 0.15);
    rec.interval = rec.reps ? Math.max(2, Math.round(rec.interval * rec.ease * 1.3)) : 3;
    rec.reps = (rec.reps || 0) + 1;
    rec.due = now + rec.interval * SRS_DAY;
  }

  rec.last = now;
  data[key] = rec;
  srsSave(quizId, data);
  return rec;
}

function srsDueCount(quizId, questions){
  const srs = srsLoad(quizId);
  const now = Date.now();
  return (questions || []).reduce((count, q, i) => {
    const rec = srs[srsKey(q, i)];
    return count + (!rec || !rec.due || rec.due <= now ? 1 : 0);
  }, 0);
}

function srsAllDue(){
  const quizzes = mergeQuizLists(DB.get('quizzes') || [], exploreAll || []);
  let total = 0;
  const perQuiz = [];
  for(const quiz of quizzes){
    if(!(quiz.questions || []).length) continue;
    const due = srsDueCount(quiz.id, quiz.questions);
    if(due > 0){
      total += due;
      perQuiz.push({ quiz, due });
    }
  }
  perQuiz.sort((a, b) => b.due - a.due);
  return { total, perQuiz };
}

function srsNextLabel(rec){
  if(!rec || !rec.due) return 'New card';
  const diff = rec.due - Date.now();
  if(diff <= 0) return 'Due now';
  if(diff < 3600000) return 'Due in ' + Math.max(1, Math.round(diff / 60000)) + ' min';
  if(diff < SRS_DAY) return 'Due in ' + Math.round(diff / 3600000) + ' h';
  return 'Due in ' + Math.round(diff / SRS_DAY) + ' d';
}

/* ═══════════════════════════════════════════════════════
   FLASHCARDS STUDY MODE
═══════════════════════════════════════════════════════ */
let fcState = { cards: [], current: 0, flipped: false, total: 0, mastered: new Set(), learning: new Set(), ratings: [0, 0, 0, 0] };

function fcBuildCards(questions){
  return (questions || []).map((q, i) => ({ ...q, _key: srsKey(q, i) }));
}

function startFlashcards(){
  if(!currentQuiz || !(currentQuiz.questions || []).length){ toast("⚠️ No questions in this quiz", "warn"); return; }
  const all = fcBuildCards(currentQuiz.questions);
  const srs = srsLoad(currentQuiz.id);
  const now = Date.now();
  const due = all.filter(card => {
    const rec = srs[card._key];
    return !rec || !rec.due || rec.due <= now;
  });
  const cards = due.length ? due : all;

  fcState = { cards, current: 0, flipped: false, total: cards.length, mastered: new Set(), learning: new Set(), ratings: [0, 0, 0, 0] };
  document.getElementById("fc-title").textContent = currentQuiz.title;
  document.getElementById("fc-badge").textContent = due.length ? "🃏 " + due.length + " due" : "🃏 Full review";
  document.getElementById("fc-card-screen").style.display = "block";
  document.getElementById("fc-complete-screen").style.display = "none";
  addActivity("flashcards", `Studied flashcards for <strong>"${currentQuiz.title}"</strong>`);
  toast(due.length ? "🃏 " + due.length + " card(s) due for review" : "🃏 All caught up — full review", "info");
  renderFlashcard();
  nav("flashcards");
}

function renderFlashcard(){
  const card = fcState.cards[fcState.current];
  if(!card){ showFcComplete(); return; }
  const el = document.getElementById("fc-card");
  el.classList.remove("flipped");
  fcState.flipped = false;
  document.getElementById("fc-q-text").textContent = card.q;
  document.getElementById("fc-cat").textContent = currentQuiz.category || "General";
  document.getElementById("fc-type").textContent = (card.type || "mcq").toUpperCase();

  const correctIdx = typeof card.correct === "number" ? card.correct : (parseInt(card.correct, 10) || 0);
  const correctAns = (card.options || [])[correctIdx] || ((card.options || [])[0] || "");
  document.getElementById("fc-answer").textContent = correctAns;
  document.getElementById("fc-explanation").textContent = card.explanation || "No additional explanation provided.";

  const rec = srsLoad(currentQuiz.id)[card._key];
  const srsEl = document.getElementById("fc-srs");
  if(srsEl) srsEl.textContent = "🧠 " + srsNextLabel(rec);

  if(card.options && card.options.length > 1){
    const allOpts = card.options.map((o, i) => (i === correctIdx ? "✓ " : "  ") + String.fromCharCode(65 + i) + ". " + o).join("\n");
    document.getElementById("fc-all-opts").textContent = allOpts;
  } else {
    document.getElementById("fc-all-opts").textContent = "";
  }

  const mastered = fcState.mastered.size;
  document.getElementById("fc-counter").textContent = (fcState.current + 1) + " / " + fcState.cards.length;
  document.getElementById("fc-prog").style.width = (fcState.total > 0 ? (mastered / fcState.total * 100) : 0) + "%";
  document.getElementById("fc-learning-count").textContent = "Still Learning: " + (fcState.total - mastered);
  document.getElementById("fc-mastered-count").textContent = "Mastered: " + mastered;
}

function flipCard(){
  const el = document.getElementById("fc-card");
  if(!el) return;
  el.classList.toggle("flipped");
  fcState.flipped = !fcState.flipped;
}

function fcRate(rating){
  const card = fcState.cards[fcState.current];
  if(!card) return;
  srsRate(currentQuiz.id, card._key, rating);
  fcState.ratings[rating] = (fcState.ratings[rating] || 0) + 1;

  fcState.cards.splice(fcState.current, 1);
  if(rating < 2){
    fcState.learning.add(card._key);
    fcState.mastered.delete(card._key);
    fcState.cards.push(card);
  } else {
    fcState.mastered.add(card._key);
    fcState.learning.delete(card._key);
  }

  if(fcState.current >= fcState.cards.length) fcState.current = 0;
  if(fcState.cards.length === 0) showFcComplete();
  else renderFlashcard();
}

function fcMark(status){
  fcRate(status === "mastered" ? 2 : 0);
}

function showFcComplete(){
  const mastered = fcState.mastered.size;
  const total = fcState.total;
  document.getElementById("fc-card-screen").style.display = "none";
  document.getElementById("fc-complete-screen").style.display = "block";
  document.getElementById("fc-res-mastered").textContent = mastered;
  document.getElementById("fc-res-learning").textContent = total - mastered;
  document.getElementById("fc-res-total").textContent = total;
  document.getElementById("fc-prog").style.width = "100%";
  const unmBtn = document.getElementById("fc-study-unmastered-btn");
  unmBtn.style.display = mastered < total ? "inline-flex" : "none";
  if(mastered < total){
    document.getElementById("fc-complete-title").textContent = "Round Finished!";
    document.getElementById("fc-complete-sub").textContent = (total - mastered) + " card(s) still need practice";
  } else {
    document.getElementById("fc-complete-title").textContent = "All Cards Mastered! 🎉";
    document.getElementById("fc-complete-sub").textContent = "Spaced repetition has scheduled the next reviews";
  }
}

function studyUnmastered(){
  const remaining = (currentQuiz.questions || [])
    .map((q, i) => ({ ...q, _key: srsKey(q, i) }))
    .filter(card => !fcState.mastered.has(card._key));
  fcState.cards = shuffle(remaining);
  fcState.current = 0;
  fcState.total = fcState.cards.length;
  fcState.learning = new Set();
  document.getElementById("fc-card-screen").style.display = "block";
  document.getElementById("fc-complete-screen").style.display = "none";
  renderFlashcard();
}

function restartFlashcards(){
  fcState.cards = shuffle(fcBuildCards(currentQuiz.questions || []));
  fcState.mastered = new Set();
  fcState.learning = new Set();
  fcState.ratings = [0, 0, 0, 0];
  fcState.current = 0;
  fcState.total = fcState.cards.length;
  document.getElementById("fc-card-screen").style.display = "block";
  document.getElementById("fc-complete-screen").style.display = "none";
  renderFlashcard();
}

function shuffleFlashcards(){
  fcState.cards = shuffle(fcState.cards);
  fcState.current = 0;
  renderFlashcard();
  toast("🔀 Cards shuffled");
}

function exitFlashcards(){
  if(window.speechSynthesis && speechSynthesis.speaking) speechSynthesis.cancel();
  nav("detail");
}

/* ═══════════════════════════════════════════════════════
   STUDY LAB
═══════════════════════════════════════════════════════ */
let labTimerState = { duration: 25 * 60, remaining: 25 * 60, running: false, interval: null };

function studyLabQuizzes(){
  return mergeQuizLists(DB.get('quizzes') || [], exploreAll || []).filter(q => (q.questions || []).length);
}

function studyLabWeak(){
  const attempts = DB.get('attempts') || [];
  const groups = new Map();
  for(const attempt of attempts){
    const id = attempt.quizId || '';
    if(!id) continue;
    const row = groups.get(id) || { quizId: id, title: attempt.quizTitle || 'Quiz', sum: 0, count: 0 };
    row.sum += Number(attempt.percentage || 0);
    row.count += 1;
    groups.set(id, row);
  }
  return [...groups.values()]
    .map(row => ({ ...row, avg: Math.round(row.sum / Math.max(1, row.count)) }))
    .sort((a, b) => a.avg - b.avg);
}

function studyLabStreak(){
  const days = new Set();
  const stamp = value => {
    const date = new Date(Number(value) || 0);
    if(!Number.isNaN(date.getTime())) days.add(date.toDateString());
  };
  (DB.get('attempts') || []).forEach(a => stamp(a.date));
  (DB.get('activity') || []).forEach(a => stamp(a.ts));
  let cursor = new Date();
  if(!days.has(cursor.toDateString())) cursor.setDate(cursor.getDate() - 1);
  let streak = 0;
  while(days.has(cursor.toDateString())){
    streak += 1;
    cursor.setDate(cursor.getDate() - 1);
  }
  return streak;
}

function loadStudyLab(){
  const quizzes = studyLabQuizzes();
  const due = srsAllDue();
  const weak = studyLabWeak();
  const attempts = DB.get('attempts') || [];
  const weakCount = weak.filter(row => row.avg < 80).length;

  document.getElementById('lab-due').textContent = due.total;
  document.getElementById('lab-weak').textContent = weakCount;
  document.getElementById('lab-attempts').textContent = attempts.length;
  document.getElementById('lab-streak').textContent = studyLabStreak();

  const next = document.getElementById('lab-next');
  if(due.total > 0){
    const first = due.perQuiz[0];
    next.innerHTML = `<div class="lab-next-icon">🃏</div>
      <div class="lab-next-body"><div class="lab-next-kicker">Next best action</div>
      <div class="lab-next-title">Review ${due.total} due card${due.total === 1 ? '' : 's'}</div>
      <div class="lab-next-sub">Start with <strong>${esc(first.quiz.title)}</strong> — spaced repetition keeps it in long-term memory.</div></div>
      <button class="btn btn-primary" onclick="labReviewDue('${esc(first.quiz.id)}')">Review now</button>`;
  } else if(weak.length){
    const row = weak[0];
    next.innerHTML = `<div class="lab-next-icon">🎯</div>
      <div class="lab-next-body"><div class="lab-next-kicker">Next best action</div>
      <div class="lab-next-title">Practice your weakest quiz</div>
      <div class="lab-next-sub"><strong>${esc(row.title)}</strong> averages ${row.avg}% across ${row.count} attempt${row.count === 1 ? '' : 's'}.</div></div>
      <button class="btn btn-primary" onclick="labPractice('${esc(row.quizId)}')">Practice</button>`;
  } else if(quizzes.length){
    next.innerHTML = `<div class="lab-next-icon">📚</div>
      <div class="lab-next-body"><div class="lab-next-kicker">Next best action</div>
      <div class="lab-next-title">Take a quiz</div>
      <div class="lab-next-sub">No cards are due. Pick a quiz or make a new one to give the scheduler something to work with.</div></div>
      <button class="btn btn-primary" onclick="nav('explore')">Explore</button>`;
  } else {
    next.innerHTML = `<div class="lab-next-icon">✨</div>
      <div class="lab-next-body"><div class="lab-next-kicker">Next best action</div>
      <div class="lab-next-title">Create your first quiz</div>
      <div class="lab-next-sub">Generate one from notes, a file, or a URL, then Study Lab will track what needs review.</div></div>
      <button class="btn btn-primary" onclick="nav('create')">Create quiz</button>`;
  }

  const dueList = document.getElementById('lab-due-list');
  dueList.innerHTML = due.perQuiz.length ? due.perQuiz.map(row => `
    <div class="lab-row">
      <div class="lab-row-icon">🃏</div>
      <div class="lab-row-main"><div class="lab-row-name">${esc(row.quiz.title)}</div>
        <div class="lab-row-meta">${row.due} due · ${esc(row.quiz.category || 'General')}</div></div>
      <button class="btn btn-secondary btn-sm" onclick="labReviewDue('${esc(row.quiz.id)}')">Review</button>
    </div>`).join('') : '<div class="lab-empty">No cards are due right now. Start a flashcard session to build your schedule.</div>';

  const weakList = document.getElementById('lab-weak-list');
  weakList.innerHTML = weak.length ? weak.slice(0, 5).map(row => `
    <div class="lab-row">
      <div class="lab-row-icon">🎯</div>
      <div class="lab-row-main"><div class="lab-row-name">${esc(row.title)}</div>
        <div class="lab-row-meta">${row.avg}% average · ${row.count} attempt${row.count === 1 ? '' : 's'}</div></div>
      <button class="btn btn-secondary btn-sm" onclick="labPractice('${esc(row.quizId)}')">Practice</button>
    </div>`).join('') : '<div class="lab-empty">No attempts yet. Play a quiz and your weak spots will appear here.</div>';

  labTimerRender();
}

function labFindQuiz(quizId){
  return studyLabQuizzes().find(quiz => quiz.id === quizId);
}

function labReviewDue(quizId){
  const quiz = labFindQuiz(quizId);
  if(!quiz){ toast('⚠️ Quiz not found — open it from Explore first', 'warn'); return; }
  currentQuiz = normalizeQuiz(quiz);
  startFlashcards();
}

function labPractice(quizId){
  const quiz = labFindQuiz(quizId);
  if(!quiz){ toast('⚠️ Quiz not found — open it from Explore first', 'warn'); return; }
  currentQuiz = normalizeQuiz(quiz);
  startPlay('study');
}

function labTimerRender(){
  const m = Math.floor(labTimerState.remaining / 60);
  const s = labTimerState.remaining % 60;
  const display = document.getElementById('lab-timer');
  if(display) display.textContent = m + ':' + String(s).padStart(2, '0');
  const toggle = document.getElementById('lab-timer-toggle');
  if(toggle) toggle.textContent = labTimerState.running ? 'Pause' : (labTimerState.remaining < labTimerState.duration ? 'Resume' : 'Start focus');
  const note = document.getElementById('lab-timer-note');
  if(note) note.textContent = labTimerState.running
    ? 'Focus mode is running. Close this tab only if you mean to stop.'
    : 'One session at a time. Finish it to log focus time.';
}

function labTimerPreset(minutes){
  if(labTimerState.interval) clearInterval(labTimerState.interval);
  labTimerState = { duration: minutes * 60, remaining: minutes * 60, running: false, interval: null };
  document.querySelectorAll('.lab-presets .pill').forEach(pill => {
    pill.classList.toggle('active', pill.textContent.trim() === String(minutes));
  });
  labTimerRender();
}

function labTimerToggle(){
  if(labTimerState.running){
    if(labTimerState.interval) clearInterval(labTimerState.interval);
    labTimerState.running = false;
    labTimerState.interval = null;
    labTimerRender();
    return;
  }
  labTimerState.running = true;
  labTimerState.interval = setInterval(() => {
    labTimerState.remaining -= 1;
    if(labTimerState.remaining <= 0){
      clearInterval(labTimerState.interval);
      labTimerState.interval = null;
      labTimerState.running = false;
      labTimerState.remaining = 0;
      labTimerRender();
      const minutes = Math.round(labTimerState.duration / 60);
      addActivity('focus', `Completed a ${minutes}-minute focus session`);
      const sessions = (DB.get('focus_sessions') || 0) + 1;
      DB.set('focus_sessions', sessions);
      toast('✅ Focus session complete — take a short break');
      const note = document.getElementById('lab-timer-note');
      if(note) note.textContent = 'Session logged. Stand up, stretch, and come back fresh.';
      return;
    }
    labTimerRender();
  }, 1000);
  labTimerRender();
}

function labTimerReset(){
  if(labTimerState.interval) clearInterval(labTimerState.interval);
  labTimerState.remaining = labTimerState.duration;
  labTimerState.running = false;
  labTimerState.interval = null;
  labTimerRender();
}

/* ═══════════════════════════════════════════════════════
   AUTRON-CALC
═══════════════════════════════════════════════════════ */
let calcState = { expr: '0', angle: 'DEG', history: [] };

function calcTab(name, btn){
  document.querySelectorAll('#view-calc .calc-panel').forEach(panel => panel.classList.remove('active'));
  document.querySelectorAll('#view-calc .calc-tabs .pill').forEach(pill => pill.classList.remove('active'));
  const panel = document.getElementById('calc-' + name);
  if(panel) panel.classList.add('active');
  if(btn) btn.classList.add('active');
  if(name === 'conv') convInit();
}

function calcHistoryLoad(){
  try{ calcState.history = JSON.parse(localStorage.getItem('qf3_calc_history')) || []; }
  catch{ calcState.history = []; }
}

function calcHistorySave(){
  try{ localStorage.setItem('qf3_calc_history', JSON.stringify(calcState.history.slice(0, 20))); }catch{}
}

function calcHistoryRender(){
  const box = document.getElementById('calc-history');
  if(!box) return;
  box.innerHTML = calcState.history.length
    ? calcState.history.map(row => `<button class="calc-hist-row" onclick="calcReuse('${esc(row.expr)}')"><span class="calc-hist-expr">${esc(row.expr)}</span><span class="calc-hist-val">= ${esc(row.result)}</span></button>`).join('')
    : '<div class="calc-hist-empty">Your calculations will appear here.</div>';
}

function calcReuse(expr){
  calcState.expr = expr;
  calcUpdateDisplay();
  const display = document.getElementById('calc-expr');
  if(display) display.focus();
}

function calcClearHistory(){
  calcState.history = [];
  calcHistorySave();
  calcHistoryRender();
}

function calcToggleAngle(){
  calcState.angle = calcState.angle === 'DEG' ? 'RAD' : 'DEG';
  const btn = document.getElementById('calc-angle');
  if(btn) btn.textContent = calcState.angle;
  calcPreview();
}

function calcPress(token){
  const exprEl = document.getElementById('calc-expr');
  let expr = calcState.expr || '0';

  if(token === 'C'){
    calcState.expr = '0';
    calcUpdateDisplay();
    calcPreview();
    return;
  }
  if(token === 'back'){
    let next = expr.slice(0, -1);
    if(!next || next === '-') next = '0';
    calcState.expr = next;
    calcUpdateDisplay();
    calcPreview();
    return;
  }
  if(token === '='){
    calcEquals();
    return;
  }
  if(token === '+/-'){
    if(expr.startsWith('-(') && expr.endsWith(')')) calcState.expr = expr.slice(2, -1);
    else if(expr !== '0') calcState.expr = '-(' + expr + ')';
    calcUpdateDisplay();
    calcPreview();
    return;
  }

  const startsFresh = expr === '0' && /^[0-9.]$/.test(token);
  calcState.expr = startsFresh ? token : expr + token;
  calcUpdateDisplay();
  calcPreview();
  if(exprEl) exprEl.focus();
}

function calcUpdateDisplay(){
  const el = document.getElementById('calc-expr');
  if(el) el.textContent = calcState.expr || '0';
}

function calcPreview(){
  const out = document.getElementById('calc-result');
  if(!out) return;
  try{
    const value = calcEval(calcState.expr, calcState.angle);
    out.textContent = calcFormat(value);
    out.classList.remove('calc-error');
  }catch{
    out.textContent = '';
    out.classList.add('calc-error');
  }
}

function calcEquals(){
  const out = document.getElementById('calc-result');
  try{
    const value = calcEval(calcState.expr, calcState.angle);
    if(!Number.isFinite(value)) throw new Error('Result is not a finite number');
    const result = calcFormat(value);
    if(out){ out.textContent = result; out.classList.remove('calc-error'); }
    calcState.history.unshift({ expr: calcState.expr, result });
    calcState.history = calcState.history.slice(0, 20);
    calcHistorySave();
    calcHistoryRender();
  }catch(err){
    if(out){ out.textContent = err && err.message ? err.message : 'Invalid expression'; out.classList.add('calc-error'); }
  }
}

function calcFormat(n){
  if(!Number.isFinite(n)) return n > 0 ? '∞' : (n < 0 ? '-∞' : 'Error');
  const abs = Math.abs(n);
  if(abs !== 0 && (abs >= 1e12 || abs < 1e-9)) return n.toExponential(6);
  return String(Math.round(n * 1e10) / 1e10);
}

function calcFactorial(n){
  if(!Number.isInteger(n) || n < 0) throw new Error('Factorial needs a whole number ≥ 0');
  if(n > 170) return Infinity;
  let out = 1;
  for(let i = 2; i <= n; i++) out *= i;
  return out;
}

function calcEval(raw, angle){
  const src = String(raw == null ? '' : raw)
    .replace(/π/g, 'pi')
    .replace(/×/g, '*')
    .replace(/÷/g, '/')
    .replace(/−/g, '-');
  if(!src.trim()) throw new Error('Empty expression');

  const tokens = [];
  const re = /\s*([0-9]*\.?[0-9]+(?:[eE][+-]?[0-9]+)?|[A-Za-z_][A-Za-z_0-9]*|[+\-*/%^!(),])/y;
  re.lastIndex = 0;
  while(re.lastIndex < src.length){
    const match = re.exec(src);
    if(!match) throw new Error('Unexpected character');
    tokens.push(match[1]);
  }

  let pos = 0;
  const peek = () => tokens[pos];
  const eat = token => { if(tokens[pos] === token){ pos += 1; return true; } return false; };
  const startsPrimary = token => token !== undefined && (/^[0-9.]/.test(token) || /^[A-Za-z_]/.test(token) || token === '(');

  function applyFn(name, args){
    const need = (count) => {
      if(args.length !== count) throw new Error(name + '() needs ' + count + ' argument' + (count === 1 ? '' : 's'));
    };
    const a = args[0];
    const toRad = value => angle === 'DEG' ? value * Math.PI / 180 : value;
    const fromRad = value => angle === 'DEG' ? value * 180 / Math.PI : value;

    switch(name){
      case 'sin': need(1); return Math.sin(toRad(a));
      case 'cos': need(1); return Math.cos(toRad(a));
      case 'tan': need(1); return Math.tan(toRad(a));
      case 'asin': need(1); return fromRad(Math.asin(a));
      case 'acos': need(1); return fromRad(Math.acos(a));
      case 'atan': need(1); return fromRad(Math.atan(a));
      case 'sqrt': need(1); if(a < 0) throw new Error('√ needs a non-negative number'); return Math.sqrt(a);
      case 'ln': need(1); if(a <= 0) throw new Error('ln needs a positive number'); return Math.log(a);
      case 'log': need(1); if(a <= 0) throw new Error('log needs a positive number'); return Math.log10(a);
      case 'abs': need(1); return Math.abs(a);
      case 'exp': need(1); return Math.exp(a);
      case 'round': need(1); return Math.round(a);
      case 'floor': need(1); return Math.floor(a);
      case 'ceil': need(1); return Math.ceil(a);
      case 'mod': need(2); return args[0] % args[1];
      case 'pow': need(2); return Math.pow(args[0], args[1]);
      default: throw new Error('Unknown function: ' + name);
    }
  }

  function parseExpr(){
    let value = parseTerm();
    while(peek() === '+' || peek() === '-'){
      const op = tokens[pos++];
      const right = parseTerm();
      value = op === '+' ? value + right : value - right;
    }
    return value;
  }

  function parseTerm(){
    let value = parseUnary();
    while(true){
      const token = peek();
      if(token === '*' || token === '/' || token === '%'){
        pos += 1;
        const right = parseUnary();
        if(token === '*') value *= right;
        else if(token === '/'){
          if(right === 0) throw new Error('Division by zero');
          value /= right;
        } else {
          if(right === 0) throw new Error('Modulo by zero');
          value %= right;
        }
      } else if(startsPrimary(token)){
        value *= parseUnary();
      } else {
        break;
      }
    }
    return value;
  }

  function parseUnary(){
    if(eat('-')) return -parseUnary();
    if(eat('+')) return parseUnary();
    return parsePower();
  }

  function parsePower(){
    const base = parsePostfix();
    if(eat('^')) return Math.pow(base, parseUnary());
    return base;
  }

  function parsePostfix(){
    let value = parsePrimary();
    while(eat('!')) value = calcFactorial(value);
    return value;
  }

  function parsePrimary(){
    const token = peek();
    if(token === undefined) throw new Error('Incomplete expression');
    if(token === '('){
      pos += 1;
      const value = parseExpr();
      if(!eat(')')) throw new Error('Missing )');
      return value;
    }
    if(/^[0-9.]/.test(token)){
      pos += 1;
      const value = Number(token);
      if(!Number.isFinite(value)) throw new Error('Invalid number');
      return value;
    }
    if(/^[A-Za-z_]/.test(token)){
      pos += 1;
      const name = token.toLowerCase();
      if(name === 'pi') return Math.PI;
      if(name === 'e') return Math.E;
      if(peek() === '('){
        pos += 1;
        const args = [];
        if(peek() !== ')'){
          args.push(parseExpr());
          while(eat(',')) args.push(parseExpr());
        }
        if(!eat(')')) throw new Error('Missing )');
        return applyFn(name, args);
      }
      throw new Error('Unknown name: ' + name);
    }
    throw new Error('Unexpected token: ' + token);
  }

  const result = parseExpr();
  if(pos < tokens.length) throw new Error('Unexpected token: ' + tokens[pos]);
  return result;
}

/* ── Unit converter ── */
const CONV_DATA = {
  Length: { units: { 'Millimetre (mm)': 0.001, 'Centimetre (cm)': 0.01, 'Metre (m)': 1, 'Kilometre (km)': 1000, 'Inch (in)': 0.0254, 'Foot (ft)': 0.3048, 'Yard (yd)': 0.9144, 'Mile (mi)': 1609.344 } },
  Mass: { units: { 'Milligram (mg)': 1e-6, 'Gram (g)': 0.001, 'Kilogram (kg)': 1, 'Tonne (t)': 1000, 'Ounce (oz)': 0.028349523125, 'Pound (lb)': 0.45359237, 'Stone (st)': 6.35029318 } },
  Time: { units: { 'Millisecond (ms)': 0.001, 'Second (s)': 1, 'Minute (min)': 60, 'Hour (h)': 3600, 'Day (d)': 86400, 'Week (wk)': 604800 } },
  Area: { units: { 'Square millimetre (mm²)': 1e-6, 'Square centimetre (cm²)': 1e-4, 'Square metre (m²)': 1, 'Hectare (ha)': 10000, 'Square kilometre (km²)': 1e6, 'Square inch (in²)': 0.00064516, 'Square foot (ft²)': 0.09290304, 'Acre': 4046.8564224 } },
  Volume: { units: { 'Millilitre (mL)': 0.001, 'Litre (L)': 1, 'Cubic metre (m³)': 1000, 'Teaspoon (tsp)': 0.00492892159375, 'Tablespoon (tbsp)': 0.01478676478125, 'Cup (US)': 0.2365882365, 'Pint (US)': 0.473176473, 'Gallon (US)': 3.785411784 } },
  Speed: { units: { 'Metre/second (m/s)': 1, 'Kilometre/hour (km/h)': 0.2777777778, 'Mile/hour (mph)': 0.44704, 'Knot (kn)': 0.5144444444 } },
  Data: { units: { 'Byte (B)': 1, 'Kilobyte (KB)': 1000, 'Kibibyte (KiB)': 1024, 'Megabyte (MB)': 1e6, 'Mebibyte (MiB)': 1048576, 'Gigabyte (GB)': 1e9, 'Gibibyte (GiB)': 1073741824, 'Terabyte (TB)': 1e12 } },
  Angle: { units: { 'Degree (°)': 1, 'Radian (rad)': 57.2957795131, 'Gradian (grad)': 0.9, 'Turn': 360 } }
};

const TEMP_UNITS = {
  'Celsius (°C)': { toC: value => value, fromC: value => value },
  'Fahrenheit (°F)': { toC: value => (value - 32) * 5 / 9, fromC: value => value * 9 / 5 + 32 },
  'Kelvin (K)': { toC: value => value - 273.15, fromC: value => value + 273.15 }
};

function convInit(){
  const cat = document.getElementById('conv-cat');
  if(!cat) return;
  if(!cat.dataset.ready){
    cat.innerHTML = Object.keys(CONV_DATA).concat('Temperature').map(name => `<option value="${esc(name)}">${esc(name)}</option>`).join('');
    cat.dataset.ready = '1';
    convRenderUnits();
  }
}

function convRenderUnits(){
  const catEl = document.getElementById('conv-cat');
  const fromEl = document.getElementById('conv-from');
  const toEl = document.getElementById('conv-to');
  if(!catEl || !fromEl || !toEl) return;
  const category = catEl.value || 'Length';
  const units = category === 'Temperature' ? Object.keys(TEMP_UNITS) : Object.keys(CONV_DATA[category].units);
  const options = units.map(name => `<option value="${esc(name)}">${esc(name)}</option>`).join('');
  fromEl.innerHTML = options;
  toEl.innerHTML = options;
  if(units.length > 1) toEl.selectedIndex = 1;
  convConvert();
}

function convConvert(){
  const catEl = document.getElementById('conv-cat');
  const fromEl = document.getElementById('conv-from');
  const toEl = document.getElementById('conv-to');
  const valueEl = document.getElementById('conv-value');
  const out = document.getElementById('conv-result');
  if(!catEl || !fromEl || !toEl || !valueEl || !out) return;

  const value = Number(valueEl.value);
  if(!Number.isFinite(value)){ out.textContent = 'Enter a number to convert.'; return; }
  const category = catEl.value;
  const from = fromEl.value;
  const to = toEl.value;
  if(!from || !to) return;

  let result;
  if(category === 'Temperature'){
    const celsius = TEMP_UNITS[from].toC(value);
    result = TEMP_UNITS[to].fromC(celsius);
  } else {
    const units = CONV_DATA[category].units;
    result = value * units[from] / units[to];
  }
  out.textContent = `${calcFormat(value)} ${from} = ${calcFormat(result)} ${to}`;
}

/* ── Grade tools ── */
function calcLetter(score){
  if(score >= 90) return 'A';
  if(score >= 80) return 'B';
  if(score >= 70) return 'C';
  if(score >= 60) return 'D';
  return 'F';
}

function calcGrades(){
  const input = document.getElementById('grade-scores');
  const out = document.getElementById('grade-result');
  if(!input || !out) return;
  const scores = String(input.value || '')
    .split(/[\s,;]+/)
    .map(part => Number(part))
    .filter(value => Number.isFinite(value));
  if(!scores.length){ out.textContent = 'Enter at least one score.'; return; }
  if(scores.some(score => score < 0 || score > 100)){ out.textContent = 'Scores must be between 0 and 100.'; return; }

  const average = scores.reduce((sum, score) => sum + score, 0) / scores.length;
  const low = Math.min(...scores);
  const high = Math.max(...scores);
  out.textContent = `Average: ${calcFormat(average)}% · Letter: ${calcLetter(average)} · Range: ${calcFormat(low)}–${calcFormat(high)}% (${scores.length} scores)`;
}

function calcTarget(){
  const current = Number((document.getElementById('target-current') || {}).value);
  const goal = Number((document.getElementById('target-goal') || {}).value);
  const weight = Number((document.getElementById('target-weight') || {}).value);
  const out = document.getElementById('target-result');
  if(!out) return;
  if(![current, goal, weight].every(Number.isFinite)){ out.textContent = 'Fill in all three fields.'; return; }
  if(weight <= 0 || weight > 100){ out.textContent = 'Final weight must be between 1 and 100.'; return; }

  const w = weight / 100;
  const required = (goal - current * (1 - w)) / w;
  if(required > 100){
    out.textContent = `You need ${calcFormat(required)}% on the final — above 100%. Aim lower or ask about extra credit.`;
  } else if(required <= 0){
    out.textContent = `You have already secured ${calcFormat(goal)}% — you need ${calcFormat(Math.max(0, required))}% on the final.`;
  } else {
    out.textContent = `Required final score: ${calcFormat(required)}% for a ${calcFormat(goal)}% overall.`;
  }
}

function initCalc(){
  calcHistoryLoad();
  calcUpdateDisplay();
  calcPreview();
  calcHistoryRender();
  convInit();
}

/* ═══════════════════════════════════════════════════════
   ACADEMIC EXAM PAPER MODE
═══════════════════════════════════════════════════════ */
let examState = { questions: [], answers: {}, timer: null, elapsed: 0, submitted: false };

function startExam(){
  if(!currentQuiz || !(currentQuiz.questions || []).length){ toast("⚠️ No questions in this quiz", "warn"); return; }
  examState = { questions: [...currentQuiz.questions], answers: {}, timer: null, elapsed: 0, submitted: false };
  document.getElementById("exam-title").textContent = currentQuiz.title;
  document.getElementById("exam-paper-subject").textContent = (currentQuiz.category || "General") + " — " + currentQuiz.title;
  document.getElementById("exam-total-marks").textContent = examState.questions.length + " Marks";
  
  const mins = Math.max(5, Math.ceil(examState.questions.length * 1.5));
  document.getElementById("exam-time-display").textContent = mins + " Minutes";
  
  const container = document.getElementById("exam-questions");
  container.innerHTML = "";
  examState.questions.forEach((q, i) => {
    const qDiv = document.createElement("div");
    qDiv.className = "exam-q";
    qDiv.id = "exam-q-" + i;
    
    let optionsHTML = "";
    if(q.type === "fill"){
      optionsHTML = `<input class="exam-fill-input" placeholder="Type your answer here..." oninput="examAnswer(${i}, this.value)" />`;
    } else {
      optionsHTML = "<div class=\"exam-mcq-opts\">" + (q.options || []).map((opt, j) => 
        `<div class="exam-mcq-opt" onclick="examSelectOpt(${i}, ${j}, this)">
          <div class="exam-checkbox">${String.fromCharCode(65 + j)}</div>
          <span>${esc(opt)}</span>
        </div>`
      ).join("") + "</div>";
    }
    
    const correctIdx = typeof q.correct === "number" ? q.correct : (parseInt(q.correct, 10) || 0);
    const correctText = (q.options || [])[correctIdx] || (q.options || [])[0] || "";
    
    const markSchemeHTML = `
      <div class="mark-scheme" id="ms-${i}">
        <div class="mark-scheme-label">Mark Scheme & Model Answer</div>
        <div style="font-size:14px;color:#7eda96;font-weight:700;margin-bottom:4px">✓ ${esc(correctText)}</div>
        <div style="font-size:13px;color:var(--muted);line-height:1.5">${esc(q.explanation || "No explanation provided.")}</div>
      </div>
    `;
    
    qDiv.innerHTML = `
      <div class="exam-q-header">
        <div style="display:flex;align-items:center;gap:10px">
          <span style="font-weight:700;font-size:14px">QUESTION ${i + 1}</span>
          <button class="audio-btn" onclick="speakText('${(q.q || "").replace(/['\"]/g, " ")}')">🔊</button>
        </div>
        <span class="exam-marks">[1 Mark]</span>
      </div>
      <div style="font-size:15px;line-height:1.6;margin-bottom:12px;font-weight:500">${esc(q.q)}</div>
      ${optionsHTML}
      ${markSchemeHTML}
    `;
    container.appendChild(qDiv);
  });
  
  const timerEl = document.getElementById("exam-timer");
  timerEl.style.display = "block";
  examState.elapsed = 0;
  if(examState.timer) clearInterval(examState.timer);
  examState.timer = setInterval(() => {
    examState.elapsed++;
    const m = Math.floor(examState.elapsed / 60);
    const s = examState.elapsed % 60;
    timerEl.textContent = m + ":" + String(s).padStart(2, "0");
  }, 1000);
  
  document.getElementById("exam-paper-screen").style.display = "block";
  document.getElementById("exam-results-screen").style.display = "none";
  examState.submitted = false;
  document.querySelectorAll(".mark-scheme").forEach(el => el.classList.remove("visible"));
  nav("exam");
}

function examSelectOpt(qIdx, optIdx, el){
  if(examState.submitted) return;
  const parent = el.closest(".exam-mcq-opts");
  parent.querySelectorAll(".exam-mcq-opt").forEach(o => o.classList.remove("selected"));
  el.classList.add("selected");
  examState.answers[qIdx] = optIdx;
}

function examAnswer(qIdx, val){
  examState.answers[qIdx] = val;
}

function toggleMarkScheme(){
  document.querySelectorAll(".mark-scheme").forEach(el => el.classList.toggle("visible"));
}

function submitExam(){
  if(examState.submitted) return;
  examState.submitted = true;
  if(examState.timer) clearInterval(examState.timer);
  
  let correct = 0;
  examState.questions.forEach((q, i) => {
    const ans = examState.answers[i];
    const qEl = document.getElementById("exam-q-" + i);
    if(q.type === "fill"){
      const userAns = String(ans || "").trim().toLowerCase();
      const canonical = String((q.options || [])[0] || "").trim().toLowerCase();
      if(userAns && userAns === canonical){
        correct++;
        if(qEl) qEl.style.borderColor = "rgba(100,200,120,.5)";
      } else {
        if(qEl) qEl.style.borderColor = "rgba(255,100,100,.4)";
      }
    } else {
      const correctIdx = typeof q.correct === "number" ? q.correct : (parseInt(q.correct, 10) || 0);
      if(ans === correctIdx){
        correct++;
        if(qEl) qEl.style.borderColor = "rgba(100,200,120,.5)";
      } else {
        if(qEl) qEl.style.borderColor = "rgba(255,100,100,.4)";
      }
    }
  });
  
  const total = examState.questions.length || 1;
  const pct = Math.round((correct / total) * 100);
  
  // Make mark schemes visible
  document.querySelectorAll(".mark-scheme").forEach(el => el.classList.add("visible"));
  
  document.getElementById("exam-paper-screen").style.display = "none";
  document.getElementById("exam-results-screen").style.display = "block";
  document.getElementById("exam-res-pct").textContent = pct + "%";
  document.getElementById("exam-rc-correct").textContent = correct;
  document.getElementById("exam-rc-wrong").textContent = total - correct;
  document.getElementById("exam-rc-marks").textContent = correct + " / " + total;
  
  const titles = pct >= 90 ? "Outstanding Distinction!" : pct >= 70 ? "Merit — Well Done!" : pct >= 50 ? "Pass" : "Revise & Retake";
  document.getElementById("exam-res-title").textContent = titles;
  
  const circ = document.getElementById("exam-res-circle");
  if(circ){ setTimeout(() => { circ.style.strokeDashoffset = 427.26 * (1 - pct / 100); }, 100); }
  
  const attempt = { quizId: currentQuiz.id, quizTitle: currentQuiz.title, score: correct, total, percentage: pct, mode: "exam", date: Date.now(), elapsed: examState.elapsed };
  const a = DB.get("attempts") || [];
  a.push(attempt);
  DB.set("attempts", a.slice(-100));
  addActivity("exam", `Completed mock exam <strong>"${currentQuiz.title}"</strong> — ${pct}% (${correct}/${total})`);
}

function reviewExamAnswers(){
  document.getElementById("exam-results-screen").style.display = "none";
  document.getElementById("exam-paper-screen").style.display = "block";
  window.scrollTo(0, 0);
}

function exitExam(){
  if(examState.timer) clearInterval(examState.timer);
  if(window.speechSynthesis && speechSynthesis.speaking) speechSynthesis.cancel();
  nav("detail");
}

/* ═══════════════════════════════════════════════════════
   MATCH SPEED GAME
═══════════════════════════════════════════════════════ */
let matchState = { pairs: [], tiles: [], selected: null, timer: null, elapsed: 0, pairsLeft: 0, penalty: 0 };

function startMatch(){
  if(!currentQuiz || !(currentQuiz.questions || []).length){ toast("⚠️ No questions in this quiz", "warn"); return; }
  const qs = shuffle([...currentQuiz.questions]).slice(0, 6);
  const pairs = qs.map((q, i) => {
    const correctIdx = typeof q.correct === "number" ? q.correct : (parseInt(q.correct, 10) || 0);
    return {
      id: i,
      question: q.q,
      answer: (q.options || [])[correctIdx] || (q.options || [])[0] || ""
    };
  });
  
  const qTiles = pairs.map(p => ({ pairId: p.id, text: p.question, isQuestion: true }));
  const aTiles = pairs.map(p => ({ pairId: p.id, text: p.answer, isQuestion: false }));
  const tiles = shuffle([...qTiles, ...aTiles]);
  
  matchState = { pairs, tiles, selected: null, timer: null, elapsed: 0, pairsLeft: pairs.length, penalty: 0 };
  
  document.getElementById("match-title").textContent = currentQuiz.title;
  document.getElementById("match-pairs-left").textContent = matchState.pairsLeft + " pairs remaining";
  document.getElementById("match-penalty").textContent = "";
  document.getElementById("match-game-screen").style.display = "block";
  document.getElementById("match-complete-screen").style.display = "none";
  
  const grid = document.getElementById("match-grid");
  grid.innerHTML = "";
  tiles.forEach((tile, idx) => {
    const div = document.createElement("div");
    div.className = "match-tile";
    div.textContent = tile.text.length > 85 ? tile.text.slice(0, 82) + "..." : tile.text;
    div.dataset.idx = idx;
    div.onclick = () => matchSelect(idx, div);
    grid.appendChild(div);
  });
  
  matchState.elapsed = 0;
  const timerEl = document.getElementById("match-timer");
  timerEl.textContent = "0.0s";
  if(matchState.timer) clearInterval(matchState.timer);
  matchState.timer = setInterval(() => {
    matchState.elapsed += 100;
    timerEl.textContent = (matchState.elapsed / 1000).toFixed(1) + "s";
  }, 100);
  
  nav("match");
}

function matchSelect(idx, el){
  const tile = matchState.tiles[idx];
  if(!tile || el.classList.contains("correct")) return;
  
  if(matchState.selected === null){
    matchState.selected = { idx, tile, el };
    el.classList.add("selected");
  } else if(matchState.selected.idx === idx){
    el.classList.remove("selected");
    matchState.selected = null;
  } else {
    const first = matchState.selected;
    const second = { idx, tile, el };
    
    if(first.tile.pairId === second.tile.pairId && first.tile.isQuestion !== second.tile.isQuestion){
      first.el.classList.remove("selected");
      first.el.classList.add("correct");
      second.el.classList.add("correct");
      matchState.pairsLeft--;
      document.getElementById("match-pairs-left").textContent = matchState.pairsLeft + " pairs remaining";
      
      if(matchState.pairsLeft === 0){
        clearInterval(matchState.timer);
        const totalTime = matchState.elapsed + matchState.penalty;
        setTimeout(() => showMatchComplete(totalTime), 500);
      }
    } else {
      first.el.classList.remove("selected");
      first.el.classList.add("wrong");
      second.el.classList.add("wrong");
      matchState.penalty += 1000;
      document.getElementById("match-penalty").textContent = "+" + (matchState.penalty / 1000).toFixed(0) + "s penalty";
      setTimeout(() => {
        first.el.classList.remove("wrong");
        second.el.classList.remove("wrong");
      }, 400);
    }
    matchState.selected = null;
  }
}

function showMatchComplete(totalTime){
  document.getElementById("match-game-screen").style.display = "none";
  document.getElementById("match-complete-screen").style.display = "block";
  document.getElementById("match-final-time").textContent = (totalTime / 1000).toFixed(1) + "s";
  
  const bestKey = "match_best_" + (currentQuiz.id || "");
  const prev = DB.get(bestKey);
  if(!prev || totalTime < prev){
    DB.set(bestKey, totalTime);
    document.getElementById("match-best-msg").textContent = prev ? "🎉 New personal best record!" : "First record set!";
  } else {
    document.getElementById("match-best-msg").textContent = "Personal best: " + (prev / 1000).toFixed(1) + "s";
  }
  
  addActivity("match", `Matched all tiles in <strong>"${currentQuiz.title}"</strong> in ${(totalTime / 1000).toFixed(1)}s`);
}

function exitMatch(){
  if(matchState.timer) clearInterval(matchState.timer);
  nav("detail");
}

/* ═══════════════════════════════════════════════════════
   REVIEW MISSED QUESTIONS
═══════════════════════════════════════════════════════ */
function reviewMissed(){
  if(!playState.wrong || !playState.wrong.length){ toast("⚠️ No missed questions to review", "warn"); return; }
  const missedList = playState.wrong.map(w => (w.question ? w.question : w));
  playState = {
    mode: "study",
    questions: shuffle(missedList),
    current: 0,
    score: 0,
    wrong: [],
    streak: 0,
    mastered: new Set(),
    startTime: Date.now(),
    timer: null,
    elapsed: 0,
    answered: false,
    answers: [],
    adaptiveLevel: 5,
    lastAnswerTime: Date.now()
  };
  document.getElementById("play-title").textContent = currentQuiz.title + " (Missed)";
  document.getElementById("play-badge").textContent = "🔥 Review";
  document.getElementById("play-badge").className = "badge play-mode-badge badge-red";
  document.getElementById("play-q-screen").style.display = "block";
  document.getElementById("play-res-screen").style.display = "none";
  document.getElementById("mastery-wrap").style.display = "none";
  const timerEl = document.getElementById("play-timer");
  if(timerEl) timerEl.style.display = "none";
  renderQ();
}

/* ═══════════════════════════════════════════════════════
   EXPORT TOOLS (Anki, Quizlet, JSON)
═══════════════════════════════════════════════════════ */
function exportAnki(){
  if(!currentQuiz || !(currentQuiz.questions || []).length){ toast("⚠️ No questions to export", "warn"); return; }
  const lines = currentQuiz.questions.map(q => {
    const correctIdx = typeof q.correct === "number" ? q.correct : (parseInt(q.correct, 10) || 0);
    const ans = (q.options || [])[correctIdx] || (q.options || [])[0] || "";
    const tags = (currentQuiz.tags || []).join(" ");
    return [q.q, ans, q.explanation || "", tags].map(f => '"' + String(f).replace(/"/g, '""') + '"').join("\t");
  });
  downloadText(lines.join("\n"), (currentQuiz.title || "quiz") + "_anki.txt", "text/plain");
  toast("📥 Exported Anki flashcards file");
}

function exportQuizlet(){
  if(!currentQuiz || !(currentQuiz.questions || []).length){ toast("⚠️ No questions to export", "warn"); return; }
  const lines = currentQuiz.questions.map(q => {
    const correctIdx = typeof q.correct === "number" ? q.correct : (parseInt(q.correct, 10) || 0);
    const ans = (q.options || [])[correctIdx] || (q.options || [])[0] || "";
    return q.q.replace(/[\t\n]/g, " ") + "\t" + ans.replace(/[\t\n]/g, " ");
  });
  downloadText(lines.join("\n"), (currentQuiz.title || "quiz") + "_quizlet.txt", "text/plain");
  toast("📥 Exported Quizlet terms file");
}

function exportJSON(){
  if(!currentQuiz){ toast("⚠️ No quiz loaded", "warn"); return; }
  downloadText(JSON.stringify(currentQuiz, null, 2), (currentQuiz.title || "quiz") + ".json", "application/json");
  toast("📥 Exported JSON file");
}

function downloadText(content, filename, mime){
  const blob = new Blob([content], { type: mime });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
}

/* ── Keyboard Shortcuts for Flashcards ── */
document.addEventListener("keydown", (e) => {
  if(activeView === "flashcards" && document.getElementById("fc-card-screen") && document.getElementById("fc-card-screen").style.display !== "none"){
    if(e.code === "Space"){ e.preventDefault(); flipCard(); }
    else if(e.code === "ArrowLeft"){ e.preventDefault(); fcRate(0); }
    else if(e.code === "ArrowRight"){ e.preventDefault(); fcRate(2); }
    else if(["Digit1","Digit2","Digit3","Digit4"].includes(e.code)){ e.preventDefault(); fcRate(Number(e.code.slice(-1)) - 1); }
  }
});
