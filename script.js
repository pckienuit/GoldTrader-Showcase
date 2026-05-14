/* ==========================================================
   GoldTrader Showcase – script.js
   ========================================================== */

// ── VERSION METADATA ───────────────────────────────────────
const VERSION_META = [
  {
    id:'v1', label:'v1', name:'GoldTraderBot', date:'January 2026',
    badge:'Origin', badgeClass:'badge-origin',
    commits:16, modules:1, lines:'~800', status:'Archived',
    githubUrl:'https://github.com/pckienuit/GoldTraderBot',
    projectKey:'GoldTraderBot',
    tech:[
      {label:'Python 3.11',type:'core'},{label:'MetaTrader5',type:'core'},
      {label:'pandas',type:'core'},{label:'numpy',type:'core'},
    ],
    innovations:[
      'Dual-strategy: M5 Trend following + M1 Grid',
      'First MT5 Python bridge integration',
      'Basic grid position management & tracking',
      'Monolithic single-file architecture',
      'Real-time price feed via MT5 API',
    ],
    outcome:'Validated the concept of Python-based MT5 algorithmic trading on XAUUSD.',
    keyFiles:[
      {folder:'Bot',   icon:'⚙', files:['main.py','config.py']},
      {folder:'Utils', icon:'◈', files:['session_utils.py','timezone_helper.py','trade_logger.py']},
      {folder:'Docs',  icon:'◎', files:['README.md']},
    ],
  },
  {
    id:'v2', label:'v2 ⭐', name:'GoldTrader2', date:'March 2026',
    badge:'Flagship', badgeClass:'badge-flagship',
    commits:136, modules:15, lines:'~6,000', status:'Production',
    githubUrl:'https://github.com/pckienuit/GoldTrader2',
    projectKey:'GoldTrader2',
    tech:[
      {label:'scikit-learn',type:'ml'},{label:'LightGBM',type:'ml'},
      {label:'Python 3.11',type:'core'},{label:'MetaTrader5',type:'core'},
      {label:'Supabase',type:'core'},{label:'Z-Score Grid',type:'core'},
    ],
    innovations:[
      '5-state ML Regime Classifier (RandomForest / LightGBM)',
      'Smart Gap Grid — Z-Score adaptive spacing',
      'Online Learning Engine — MFE/MAE auto-tuning',
      'Real-time cloud monitoring via Supabase',
      '12+ multi-layer risk protection system',
      'Session-aware trading (Asia / EU / US / Overlap)',
      'Economic news filter (FOMC, NFP, CPI)',
      'High-precision backtesting engine',
    ],
    outcome:'Full production system — live-traded on MT5 with Supabase dashboard monitoring.',
    keyFiles:[
      {folder:'Core',         icon:'⚙', files:['config.py','run_bot.py','execution_mt5.py','utils.py']},
      {folder:'Intelligence', icon:'◈', files:['ml_regime.py','learning_engine.py','data_provider.py']},
      {folder:'Risk',         icon:'◉', files:['risk_manager.py','news_filter.py','basket_manager.py']},
      {folder:'Cloud',        icon:'◎', files:['cloud_reporter.py','state_manager.py']},
      {folder:'Backtest',     icon:'◷', files:['backtester_engine.py','strategy_logic.py']},
    ],
  },
  {
    id:'v3', label:'v3', name:'GoldTrader3', date:'March 2026',
    badge:'Experimental', badgeClass:'badge-exp',
    commits:13, modules:8, lines:'~3,200', status:'Experimental',
    githubUrl:'https://github.com/pckienuit/GoldTrader3',
    projectKey:'GoldTrader3',
    tech:[
      {label:'Python 3.11',type:'core'},{label:'MetaTrader5',type:'core'},
      {label:'Deep OOP',type:'core'},{label:'ABC Pattern',type:'core'},
    ],
    innovations:[
      'Full OOP refactoring — Single Responsibility Principle',
      'Abstract base classes for all strategy modules',
      'Dependency injection for testability',
      'Strict module boundary enforcement',
      'Improved unit-test surface area',
    ],
    outcome:'Architectural research — how to properly modularize a complex trading system.',
    keyFiles:[
      {folder:'Core',    icon:'⚙', files:['main.py','runner.py']},
      {folder:'Modules', icon:'◈', files:['fetch_mt5_data.py']},
      {folder:'Docs',    icon:'◎', files:['requirements.txt']},
    ],
  },
  {
    id:'v4', label:'v4', name:'GoldTrader4', date:'March 2026',
    badge:'Experimental', badgeClass:'badge-exp',
    commits:6, modules:5, lines:'~2,100', status:'Research',
    githubUrl:'https://github.com/pckienuit/GoldTrader4',
    projectKey:'GoldTrader4',
    tech:[
      {label:'Python 3.11',type:'core'},{label:'MetaTrader5',type:'core'},
      {label:'scikit-fuzzy',type:'ml'},{label:'scipy',type:'ml'},
      {label:'numpy',type:'core'},
    ],
    innovations:[
      'First introduction of Fuzzy Logic decision-making',
      'Membership function engineering for market states',
      'Defuzzification for risk-size determination',
      'Fuzzy ADX / RSI composite signal processing',
      'Quant math utility library (quant_math.py)',
    ],
    outcome:'Proved feasibility of fuzzy logic for trading; laid groundwork for v5 & v6.',
    keyFiles:[
      {folder:'Core',  icon:'⚙', files:['main.py','config.py','mt5_execution.py']},
      {folder:'Fuzzy', icon:'◈', files:['fuzzy_brain.py','quant_math.py']},
      {folder:'Risk',  icon:'◉', files:['risk_manager.py','position_manager.py']},
      {folder:'Data',  icon:'◷', files:['data_fetcher.py','run_backtest.py']},
    ],
  },
  {
    id:'v5', label:'v5', name:'GoldTrader5', date:'April 2026',
    badge:'Advanced', badgeClass:'badge-research',
    commits:10, modules:10, lines:'~4,800', status:'Research',
    githubUrl:'https://github.com/pckienuit/GoldTrader5',
    projectKey:'GoldTrader5',
    tech:[
      {label:'Python 3.11',type:'core'},{label:'MetaTrader5',type:'core'},
      {label:'State Machine',type:'ml'},{label:'scikit-fuzzy',type:'ml'},
      {label:'KMeans',type:'ml'},
    ],
    innovations:[
      'Hierarchical Finite State Machine (FSM) architecture',
      'Fuzzy Brain — multi-input fuzzy decision engine',
      'Cluster-based market regime detection (K-Means)',
      'State transition guard conditions',
      'Unified position lifecycle state management',
    ],
    outcome:'Demonstrated that FSM produces more deterministic, auditable trading behavior.',
    keyFiles:[
      {folder:'Core',    icon:'⚙', files:['main.py','config.py','run_bot.py','mt5_execution.py']},
      {folder:'FSM',     icon:'◈', files:['state_machine.py','adaptive_engine.py','cluster_engine.py']},
      {folder:'Fuzzy',   icon:'◉', files:['fuzzy_brain.py','veto_filter.py']},
      {folder:'Support', icon:'◎', files:['data_fetcher.py','position_manager.py','risk_manager.py','trade_logger.py']},
    ],
  },
  {
    id:'v6', label:'v6', name:'GoldTrader6', date:'May 2026',
    badge:'Latest Research', badgeClass:'badge-research',
    commits:8, modules:9, lines:'~4,200', status:'Active Research',
    githubUrl:'https://github.com/pckienuit/GoldTrader6',
    projectKey:'GoldTrader6',
    tech:[
      {label:'Python 3.11',type:'core'},{label:'MetaTrader5',type:'core'},
      {label:'ANFIS',type:'ml'},{label:'scikit-fuzzy',type:'ml'},
      {label:'scipy',type:'ml'},{label:'numpy',type:'core'},
    ],
    innovations:[
      'ANFIS — Adaptive Neuro-Fuzzy Inference System for risk',
      'Hybrid neural + fuzzy architecture for SL/TP sizing',
      'Online ANFIS weight adaptation from trade history',
      'Advanced composite indicator engine',
      'Fuzzy ATR-based grid parameter optimization',
    ],
    outcome:'Latest frontier — exploring neural-fuzzy hybrids for adaptive risk management.',
    keyFiles:[
      {folder:'Core',      icon:'⚙', files:['main.py','config.py','execution_module.py','state_module.py']},
      {folder:'ANFIS',     icon:'◈', files:['anfis_risk_module.py','fuzzy_module.py','indicator_module.py']},
      {folder:'Optimizer', icon:'◉', files:['atr_optimizer.py','optimal_combination.py','optimize_strategy.py']},
      {folder:'Backtest',  icon:'◷', files:['backtest_runner.py','backtest_isolated.py','data_module.py']},
    ],
  },
];

// ── HELPERS ────────────────────────────────────────────────
function fileIcon(n){ return n.endsWith('.py')?'🐍':n.endsWith('.md')?'📄':n.endsWith('.json')?'{}':'📋'; }
function fileLang(n){ return n.endsWith('.py')?'Python':n.endsWith('.md')?'Markdown':'Text'; }
function escHtml(s){ return s.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;'); }

// ── SYNTAX HIGHLIGHT ───────────────────────────────────────
function highlightPy(raw){
  const KW=/\b(def|class|import|from|return|if|elif|else|for|while|in|not|and|or|is|None|True|False|try|except|finally|with|as|pass|raise|yield|lambda|global|nonlocal|assert|del|break|continue|async|await)\b/g;
  return raw.split('\n').map(line=>{
    if(/^\s*#/.test(line)) return `<span class="syn-cmt">${escHtml(line)}</span>`;
    let o=escHtml(line);
    o=o.replace(/(#[^"']*)$/,'<span class="syn-cmt">$1</span>');
    o=o.replace(/(@\w[\w.]*)/g,'<span class="syn-deco">$1</span>');
    o=o.replace(/("(?:[^"\\]|\\.)*?"|'(?:[^'\\]|\\.)*?')/g,'<span class="syn-str">$1</span>');
    o=o.replace(KW,'<span class="syn-kw">$1</span>');
    o=o.replace(/\b(self|cls)\b/g,'<span class="syn-self">$1</span>');
    o=o.replace(/\b(\d+\.?\d*)\b/g,'<span class="syn-num">$1</span>');
    return o;
  }).join('\n');
}

// ── OPEN FILE ──────────────────────────────────────────────
function openFile(proj, file, wrap){
  const data = (typeof PROJECT_DATA!=='undefined') && PROJECT_DATA[proj] && PROJECT_DATA[proj].files;
  if(!data) return;
  const content = data[file] || '';
  wrap.querySelectorAll('.cv-file-item').forEach(el=>el.classList.toggle('active', el.dataset.file===file));
  const fnEl=document.getElementById(`cv-fname-${proj}`);
  const lgEl=document.getElementById(`cv-lang-${proj}`);
  if(fnEl) fnEl.textContent=file;
  if(lgEl) lgEl.textContent=fileLang(file);
  const area=document.getElementById(`cv-code-${proj}`);
  if(!area) return;
  const html=file.endsWith('.py')?highlightPy(content):escHtml(content);
  const lines=html.split('\n'), lim=400, shown=lines.slice(0,lim).join('\n');
  const more=lines.length>lim?`\n\n<span style="color:#546E7A;font-style:italic">… ${lines.length-lim} more lines — view full source on GitHub</span>`:'';
  area.innerHTML=`<pre>${shown}${more}</pre>`;
  area.scrollTop=0;
}

// ── BUILD CODE VIEWER ──────────────────────────────────────
function buildCodeViewer(containerId, v){
  const wrap=document.getElementById(containerId);
  if(!wrap) return;
  const hasData=(typeof PROJECT_DATA!=='undefined')&&PROJECT_DATA[v.projectKey];
  const allFiles=hasData?Object.keys(PROJECT_DATA[v.projectKey].files||[]):[];
  let treeHtml='', firstFile=null;

  if(hasData && v.keyFiles){
    v.keyFiles.forEach((grp,gi)=>{
      const valid=grp.files.filter(f=>allFiles.includes(f));
      if(!valid.length) return;
      if(!firstFile) firstFile=valid[0];
      const items=valid.map(f=>`<div class="cv-file-item" data-file="${f}" data-proj="${v.projectKey}" title="${f}"><span class="cv-file-icon">${fileIcon(f)}</span>${f}</div>`).join('');
      treeHtml+=`<div class="cv-folder-group"><div class="cv-folder" data-gi="${gi}"><span class="cv-folder-arrow">▾</span><span class="cv-folder-icon">${grp.icon}</span><span class="cv-folder-label">${grp.folder}</span></div><div class="cv-folder-files" data-group="${gi}">${items}</div></div>`;
    });
  }

  if(!hasData || !v.keyFiles || !firstFile){
    wrap.innerHTML=`<div class="code-viewer-panel"><div class="cv-toolbar"><div class="cv-dots"><span class="cv-dot"></span><span class="cv-dot"></span><span class="cv-dot"></span></div><span class="cv-filename">${v.name}</span><span></span></div><div class="cv-no-data"><span class="cv-no-data-icon">◈</span><strong>View full source on GitHub</strong><span style="font-size:.8rem;color:var(--text-dim)">Code data not available inline for this version</span><a href="${v.githubUrl}" target="_blank" class="btn btn-outline btn-sm" style="margin-top:.5rem">↗ Open ${v.name}</a></div></div>`;
    return;
  }

  wrap.innerHTML=`
    <div class="code-viewer-panel">
      <div class="cv-toolbar">
        <div class="cv-dots"><span class="cv-dot"></span><span class="cv-dot"></span><span class="cv-dot"></span></div>
        <span class="cv-filename" id="cv-fname-${v.projectKey}">select a file</span>
        <span class="cv-lang-badge" id="cv-lang-${v.projectKey}">—</span>
      </div>
      <div class="cv-body">
        <div class="cv-filetree" id="cv-tree-${v.projectKey}">${treeHtml}</div>
        <div class="cv-resizer" id="cv-resizer-${v.projectKey}"></div>
        <div class="cv-code-area" id="cv-code-${v.projectKey}"><div class="cv-empty"><span style="font-size:1.4rem;opacity:.35">⬅</span>Select a file to view source</div></div>
      </div>
    </div>`;

  // Folder toggle
  wrap.querySelectorAll('.cv-folder').forEach(f=>{
    f.addEventListener('click',()=>{
      const gi=f.dataset.gi;
      f.classList.toggle('collapsed');
      wrap.querySelector(`.cv-folder-files[data-group="${gi}"]`).classList.toggle('hidden');
    });
  });

  // File click
  wrap.querySelectorAll('.cv-file-item').forEach(el=>{
    el.addEventListener('click',()=>openFile(v.projectKey, el.dataset.file, wrap));
  });

  // Resizable drag
  const resizer=document.getElementById(`cv-resizer-${v.projectKey}`);
  const tree=document.getElementById(`cv-tree-${v.projectKey}`);
  let startX, startW;
  resizer.addEventListener('mousedown',e=>{
    startX=e.clientX; startW=tree.offsetWidth;
    resizer.classList.add('dragging');
    document.body.style.cursor='col-resize';
    document.body.style.userSelect='none';
    const onMove=e=>{
      const w=Math.max(100,Math.min(340,startW+(e.clientX-startX)));
      tree.style.width=w+'px';
    };
    const onUp=()=>{
      resizer.classList.remove('dragging');
      document.body.style.cursor='';
      document.body.style.userSelect='';
      document.removeEventListener('mousemove',onMove);
      document.removeEventListener('mouseup',onUp);
    };
    document.addEventListener('mousemove',onMove);
    document.addEventListener('mouseup',onUp);
    e.preventDefault();
  });

  // Auto open first file
  openFile(v.projectKey, firstFile, wrap);
}

// ── BUILD EXPLORER ─────────────────────────────────────────
function buildExplorer(){
  const root=document.getElementById('explorerRoot');
  if(!root) return;

  const tabsHtml=VERSION_META.map((v,i)=>`<button class="explorer-tab${i===0?' active':''}" data-ver="${v.id}">${v.label}</button>`).join('');

  const panelsHtml=VERSION_META.map((v,i)=>{
    const chips=v.tech.map(t=>`<span class="tech-chip ${t.type}">${t.label}</span>`).join('');
    const innov=v.innovations.map(s=>`<li>${s}</li>`).join('');
    return `<div class="explorer-panel${i===0?' active':''}" id="panel-${v.id}">
      <div class="version-info-panel">
        <div class="vi-header"><span class="badge ${v.badgeClass}">${v.badge}</span><div class="vi-name">${v.name}</div><div class="vi-date">${v.date}</div></div>
        <div class="vi-stats">
          <div class="vi-stat"><span class="vi-stat-val">${v.commits}</span><span class="vi-stat-label">Commits</span></div>
          <div class="vi-stat"><span class="vi-stat-val">${v.modules}</span><span class="vi-stat-label">Modules</span></div>
          <div class="vi-stat"><span class="vi-stat-val">${v.lines}</span><span class="vi-stat-label">Lines</span></div>
          <div class="vi-stat"><span class="vi-stat-val">${v.status}</span><span class="vi-stat-label">Status</span></div>
        </div>
        <div class="vi-section-title">Tech Stack</div>
        <div class="tech-chips">${chips}</div>
        <div class="vi-section-title">Key Innovations</div>
        <ul class="vi-innovations">${innov}</ul>
        <div class="vi-outcome">"${v.outcome}"</div>
        <div class="vi-github-btn"><a href="${v.githubUrl}" target="_blank" class="btn btn-outline btn-sm" style="width:100%;justify-content:center;">↗ View on GitHub</a></div>
      </div>
      <div id="cv-wrap-${v.id}"></div>
    </div>`;
  }).join('');

  root.innerHTML=`<div class="explorer-tabs">${tabsHtml}</div><div>${panelsHtml}</div>`;

  root.querySelectorAll('.explorer-tab').forEach(tab=>{
    tab.addEventListener('click',()=>{
      const id=tab.dataset.ver;
      root.querySelectorAll('.explorer-tab').forEach(t=>t.classList.remove('active'));
      root.querySelectorAll('.explorer-panel').forEach(p=>p.classList.remove('active'));
      tab.classList.add('active');
      document.getElementById(`panel-${id}`).classList.add('active');
      const w=document.getElementById(`cv-wrap-${id}`);
      if(w&&!w.dataset.built){ buildCodeViewer(`cv-wrap-${id}`, VERSION_META.find(x=>x.id===id)); w.dataset.built='1'; }
    });
  });

  // Build first eagerly
  buildCodeViewer(`cv-wrap-v1`, VERSION_META[0]);
  document.getElementById('cv-wrap-v1').dataset.built='1';
}

// ── PARTICLES ──────────────────────────────────────────────
function initParticles(){
  const canvas=document.getElementById('hero-canvas'); if(!canvas) return;
  const ctx=canvas.getContext('2d');
  let W=canvas.width=window.innerWidth, H=canvas.height=window.innerHeight;
  window.addEventListener('resize',()=>{ W=canvas.width=window.innerWidth; H=canvas.height=window.innerHeight; });
  const P=Array.from({length:80},()=>({x:Math.random()*W,y:Math.random()*H,r:Math.random()*1.5+.3,dx:(Math.random()-.5)*.4,dy:(Math.random()-.5)*.4,a:Math.random()*.5+.1}));
  (function loop(){
    ctx.clearRect(0,0,W,H);
    P.forEach(p=>{ p.x+=p.dx; p.y+=p.dy; if(p.x<0||p.x>W)p.dx*=-1; if(p.y<0||p.y>H)p.dy*=-1; ctx.beginPath(); ctx.arc(p.x,p.y,p.r,0,Math.PI*2); ctx.fillStyle=`rgba(245,158,11,${p.a})`; ctx.fill(); });
    for(let i=0;i<P.length;i++) for(let j=i+1;j<P.length;j++){ const dx=P[i].x-P[j].x,dy=P[i].y-P[j].y,d=Math.sqrt(dx*dx+dy*dy); if(d<120){ ctx.beginPath(); ctx.moveTo(P[i].x,P[i].y); ctx.lineTo(P[j].x,P[j].y); ctx.strokeStyle=`rgba(245,158,11,${.08*(1-d/120)})`; ctx.lineWidth=.5; ctx.stroke(); } }
    requestAnimationFrame(loop);
  })();
}

// ── RADAR ──────────────────────────────────────────────────
function initRadar(){
  const c=document.getElementById('radar-chart'); if(!c) return;
  const ctx=c.getContext('2d'),W=c.width,H=c.height,cx=W/2,cy=H/2,R=Math.min(cx,cy)-48;
  const labels=['Docs','Coding','Data','Abstract','Backtest','Optimize','PaperTrade'],scores=[.5,.7,.4,.6,.7,.8,.9];
  const N=labels.length,angle=i=>(Math.PI*2*i)/N-Math.PI/2;
  [.25,.5,.75,1].forEach(f=>{ ctx.beginPath(); for(let i=0;i<=N;i++){const a=angle(i);i===0?ctx.moveTo(cx+Math.cos(a)*R*f,cy+Math.sin(a)*R*f):ctx.lineTo(cx+Math.cos(a)*R*f,cy+Math.sin(a)*R*f);} ctx.strokeStyle='rgba(51,65,85,.8)'; ctx.lineWidth=1; ctx.stroke(); });
  ctx.font='11px Space Grotesk,sans-serif'; ctx.textAlign='center'; ctx.textBaseline='middle';
  labels.forEach((l,i)=>{ const a=angle(i); ctx.beginPath(); ctx.moveTo(cx,cy); ctx.lineTo(cx+Math.cos(a)*R,cy+Math.sin(a)*R); ctx.strokeStyle='rgba(51,65,85,.6)'; ctx.stroke(); ctx.fillStyle='#94A3B8'; ctx.fillText(l,cx+Math.cos(a)*(R+22),cy+Math.sin(a)*(R+22)); });
  ctx.beginPath(); scores.forEach((s,i)=>{ const a=angle(i),x=cx+Math.cos(a)*R*s,y=cy+Math.sin(a)*R*s; i===0?ctx.moveTo(x,y):ctx.lineTo(x,y); }); ctx.closePath(); ctx.fillStyle='rgba(245,158,11,.18)'; ctx.fill(); ctx.strokeStyle='#F59E0B'; ctx.lineWidth=2; ctx.stroke();
  scores.forEach((s,i)=>{ const a=angle(i); ctx.beginPath(); ctx.arc(cx+Math.cos(a)*R*s,cy+Math.sin(a)*R*s,4,0,Math.PI*2); ctx.fillStyle='#FBBF24'; ctx.fill(); });
}

// ── REVEAL + COUNT-UP ──────────────────────────────────────
function initReveal(){
  const countUp=el=>{ const t=+el.dataset.target,step=Math.ceil(t/40); let c=0; const iv=setInterval(()=>{ c=Math.min(c+step,t); el.textContent=c; if(c>=t)clearInterval(iv); },30); };
  const obs=new IntersectionObserver(entries=>entries.forEach(e=>{ if(e.isIntersecting){ e.target.classList.add('visible'); e.target.querySelectorAll('[data-target]').forEach(countUp); obs.unobserve(e.target); } }),{threshold:.12});
  document.querySelectorAll('.reveal').forEach(el=>obs.observe(el));
  const hObs=new IntersectionObserver(entries=>{ if(entries[0].isIntersecting){ document.querySelectorAll('[data-target]').forEach(countUp); hObs.disconnect(); } },{threshold:.3});
  const hero=document.getElementById('hero'); if(hero) hObs.observe(hero);
  if(window.matchMedia('(prefers-reduced-motion: reduce)').matches) document.querySelectorAll('.reveal').forEach(el=>el.classList.add('visible'));
}

// ── PERFORMANCE CHARTS ─────────────────────────────────────
function initPerfCharts(){

  // -- Regime Donut Chart (main branch - 621 trades) --
  const regimeCanvas = document.getElementById('chart-regime');
  if(regimeCanvas){
    const ctx = regimeCanvas.getContext('2d');
    const W = regimeCanvas.width = regimeCanvas.offsetWidth;
    const H = regimeCanvas.height = 200;
    const cx = W/2, cy = H/2, R = Math.min(cx,cy) - 20, r = R * 0.55;

    const regimes = [
      { name:'TRENDING', count:330, wr:40.9, profit:319.18, color:'#F59E0B' },
      { name:'PENDING_BREAKOUT', count:271, wr:41.0, profit:83.87, color:'#38BDF8' },
      { name:'SIDEWAYS', count:7, wr:28.6, profit:-15.71, color:'#64748B' },
      { name:'STRONG_TREND', count:7, wr:14.3, profit:8.14, color:'#22C55E' },
      { name:'MILD_TREND', count:6, wr:33.3, profit:3.60, color:'#334155' },
    ];
    const total = regimes.reduce((s,r)=>s+r.count,0);
    let startAngle = -Math.PI/2;

    regimes.forEach(reg=>{
      const slice = (reg.count/total) * Math.PI * 2;
      ctx.beginPath();
      ctx.arc(cx, cy, R, startAngle, startAngle+slice);
      ctx.arc(cx, cy, r, startAngle+slice, startAngle, true);
      ctx.closePath();
      ctx.fillStyle = reg.color;
      ctx.fill();
      startAngle += slice;
    });

    // Center text
    ctx.fillStyle = '#F8FAFC';
    ctx.font = 'bold 22px Archivo, sans-serif';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText('621', cx, cy-8);
    ctx.fillStyle = '#94A3B8';
    ctx.font = '10px Space Grotesk, sans-serif';
    ctx.fillText('main', cx, cy+10);

    // Legend
    const legend = document.getElementById('legend-regime');
    if(legend){
      legend.innerHTML = regimes.filter(r=>r.count>5).map(r=>
        `<span class="legend-item"><span class="legend-dot" style="background:${r.color}"></span>${r.name} (${r.count}) ${r.profit>=0?'+':''}$${r.profit.toFixed(0)}</span>`
      ).join('');
    }
  }

  // -- Session Bar Chart (main branch) --
  const sessCanvas = document.getElementById('chart-sessions');
  if(sessCanvas){
    const ctx = sessCanvas.getContext('2d');
    const W = sessCanvas.width = sessCanvas.offsetWidth;
    const H = sessCanvas.height = 200;

    const sessions = [
      { name:'Asia', count:221, profit:49.68, wr:38.0, color:'#38BDF8' },
      { name:'Europe', count:160, profit:68.81, wr:38.8, color:'#F59E0B' },
      { name:'US', count:157, profit:112.34, wr:43.9, color:'#22C55E' },
      { name:'EU-US', count:82, profit:123.09, wr:42.7, color:'#FBBF24' },
    ];
    const maxCount = Math.max(...sessions.map(s=>s.count));
    const padL = 60, padR = 20, padT = 10, padB = 30;
    const chartW = W - padL - padR;
    const barH = 28, gap = 12;

    sessions.forEach((s,i)=>{
      const y = padT + i * (barH + gap);
      const barW = (s.count / maxCount) * chartW;

      // Label
      ctx.fillStyle = '#94A3B8';
      ctx.font = '11px Space Grotesk, sans-serif';
      ctx.textAlign = 'right';
      ctx.textBaseline = 'middle';
      ctx.fillText(s.name, padL - 8, y + barH/2);

      // Bar bg
      ctx.fillStyle = '#1E293B';
      ctx.beginPath();
      ctx.roundRect(padL, y, chartW, barH, 4);
      ctx.fill();

      // Bar fill
      ctx.fillStyle = s.color + '80';
      ctx.beginPath();
      ctx.roundRect(padL, y, barW, barH, 4);
      ctx.fill();
      ctx.strokeStyle = s.color;
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.roundRect(padL, y, barW, barH, 4);
      ctx.stroke();

      // Value
      ctx.fillStyle = '#F8FAFC';
      ctx.font = 'bold 11px Archivo, sans-serif';
      ctx.textAlign = 'left';
      ctx.fillText(`${s.count} trades`, padL + barW + 6, y + barH/2 - 5);
      ctx.fillStyle = s.profit >= 0 ? '#22C55E' : '#EF4444';
      ctx.font = '10px Space Grotesk, sans-serif';
      ctx.fillText(`+$${Math.abs(s.profit).toFixed(0)}`, padL + barW + 6, y + barH/2 + 8);
    });
  }

  // -- Daily PnL Bar Chart --
  const dailyCanvas = document.getElementById('chart-daily');
  if(dailyCanvas){
    const ctx = dailyCanvas.getContext('2d');
    const W = dailyCanvas.width = dailyCanvas.offsetWidth;
    const H = dailyCanvas.height = 200;

    const days = [
      { date:'Mar 02', trades:55, profit:-28.14, wr:36.2 },
      { date:'Mar 03', trades:116, profit:-36.61, wr:46.1 },
      { date:'Mar 04', trades:158, profit:-53.77, wr:42.7 },
      { date:'Mar 05', trades:172, profit:-65.35, wr:41.2 },
    ];

    const padL = 45, padR = 15, padT = 15, padB = 35;
    const chartW = W - padL - padR;
    const chartH = H - padT - padB;
    const maxVal = Math.max(...days.map(d=>Math.abs(d.profit)));
    const barW = Math.min(40, (chartW / days.length) * 0.6);
    const spacing = chartW / days.length;

    // Zero line
    const zeroY = padT + chartH * 0.15;
    ctx.strokeStyle = '#334155';
    ctx.lineWidth = 1;
    ctx.setLineDash([4,4]);
    ctx.beginPath();
    ctx.moveTo(padL, zeroY);
    ctx.lineTo(W - padR, zeroY);
    ctx.stroke();
    ctx.setLineDash([]);
    ctx.fillStyle = '#64748B';
    ctx.font = '9px Space Grotesk, sans-serif';
    ctx.textAlign = 'right';
    ctx.fillText('$0', padL - 5, zeroY + 3);

    days.forEach((d,i)=>{
      const x = padL + i * spacing + spacing/2 - barW/2;
      const barH = (Math.abs(d.profit) / maxVal) * (chartH * 0.75);
      const y = zeroY;
      const color = d.profit >= 0 ? '#22C55E' : '#EF4444';

      // Bar
      ctx.fillStyle = color + '40';
      ctx.beginPath();
      ctx.roundRect(x, y, barW, barH, [0,0,4,4]);
      ctx.fill();
      ctx.strokeStyle = color;
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.roundRect(x, y, barW, barH, [0,0,4,4]);
      ctx.stroke();

      // Value label
      ctx.fillStyle = color;
      ctx.font = 'bold 10px Archivo, sans-serif';
      ctx.textAlign = 'center';
      ctx.fillText(`-$${Math.abs(d.profit).toFixed(0)}`, x + barW/2, y + barH + 14);

      // Date label
      ctx.fillStyle = '#94A3B8';
      ctx.font = '10px Space Grotesk, sans-serif';
      ctx.fillText(d.date, x + barW/2, H - 8);

      // Trades count on top
      ctx.fillStyle = '#64748B';
      ctx.font = '9px Space Grotesk, sans-serif';
      ctx.fillText(`${d.trades}t`, x + barW/2, y - 6);
    });
  }
}

// ── SCROLL SPY ─────────────────────────────────────────────
function initScrollSpy(){
  const sections = document.querySelectorAll('section[id]');
  const navLinks = document.querySelectorAll('.nav-links a[href^="#"]');

  const observer = new IntersectionObserver(entries => {
    entries.forEach(entry => {
      if(entry.isIntersecting){
        const id = entry.target.id;
        navLinks.forEach(a => {
          a.classList.toggle('nav-active', a.getAttribute('href') === `#${id}`);
        });
      }
    });
  }, { rootMargin: '-20% 0px -70% 0px', threshold: 0 });

  sections.forEach(s => observer.observe(s));
}

// ── HAMBURGER MENU ─────────────────────────────────────────
function initHamburger(){
  const btn = document.getElementById('nav-hamburger');
  const navLinks = document.querySelector('.nav-links');
  if(!btn || !navLinks) return;

  btn.addEventListener('click', e => {
    e.stopPropagation();
    btn.classList.toggle('open');
    navLinks.classList.toggle('mobile-open');
  });

  // Close on link click
  navLinks.querySelectorAll('a').forEach(a => {
    a.addEventListener('click', () => {
      btn.classList.remove('open');
      navLinks.classList.remove('mobile-open');
    });
  });

  // Close on outside click
  document.addEventListener('click', e => {
    if(!btn.contains(e.target) && !navLinks.contains(e.target)){
      btn.classList.remove('open');
      navLinks.classList.remove('mobile-open');
    }
  });
}

// ── TOGGLE SECTION (Show More / Show Less) ─────────────────
function toggleSection(wrapId, btnId) {
  const wrap = document.getElementById(wrapId);
  const btn  = document.getElementById(btnId);
  if (!wrap || !btn) return;

  const isOpen = wrap.classList.toggle('expanded');
  btn.classList.toggle('open', isOpen);
  btn.querySelector('span') && (btn.querySelector('span').textContent = isOpen ? 'Show Less' : 'Show More');

  // Update text node (the button text is a text node after the SVG)
  const textNode = [...btn.childNodes].find(n => n.nodeType === 3 && n.textContent.trim());
  if (textNode) textNode.textContent = isOpen ? ' Show Less' : ' Show More';
}

// ── MAIN ───────────────────────────────────────────────────
document.addEventListener('DOMContentLoaded',()=>{
  initParticles();
  initRadar();
  initPerfCharts();
  initReveal();
  buildExplorer();
  initScrollSpy();
  initHamburger();
});
