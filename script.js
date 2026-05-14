/* =====================================================
   GoldTrader Showcase – script.js
   ===================================================== */

// ── VERSION METADATA ──────────────────────────────────
const VERSION_META = [
  {
    id: 'v1', label: 'v1', name: 'GoldTraderBot', date: 'January 2026',
    badge: 'Origin', badgeClass: 'badge-origin',
    commits: 16, modules: 1, lines: '~800', status: 'Archived',
    githubUrl: 'https://github.com/pckienuit/GoldTraderBot',
    projectKey: 'GoldTraderBot',
    tech: [
      { label: 'Python 3.11', type: 'core' }, { label: 'MetaTrader5', type: 'core' },
      { label: 'pandas', type: 'core' },       { label: 'numpy', type: 'core' },
    ],
    innovations: [
      'Dual-strategy: M5 Trend following + M1 Grid',
      'First MT5 Python bridge integration',
      'Basic grid position management & tracking',
      'Monolithic single-file architecture',
      'Real-time price feed via MT5 API',
    ],
    outcome: 'Validated the concept of Python-based MT5 algorithmic trading on XAUUSD.',
  },
  {
    id: 'v2', label: 'v2 ⭐', name: 'GoldTrader2', date: 'March 2026',
    badge: 'Flagship', badgeClass: 'badge-flagship',
    commits: 136, modules: 15, lines: '~6,000', status: 'Production',
    githubUrl: 'https://github.com/pckienuit/GoldTrader2',
    projectKey: 'GoldTrader2',
    tech: [
      { label: 'scikit-learn', type: 'ml' }, { label: 'LightGBM', type: 'ml' },
      { label: 'Python 3.11', type: 'core' },{ label: 'MetaTrader5', type: 'core' },
      { label: 'Supabase', type: 'core' },   { label: 'Z-Score Grid', type: 'core' },
      { label: 'pandas', type: 'core' },     { label: 'numpy', type: 'core' },
    ],
    innovations: [
      '5-state ML Regime Classifier (RandomForest / LightGBM)',
      'Smart Gap Grid — Z-Score adaptive spacing',
      'Online Learning Engine — MFE/MAE auto-tuning',
      'Real-time cloud monitoring via Supabase',
      '12+ multi-layer risk protection system',
      'Session-aware trading (Asia / EU / US / Overlap)',
      'Economic news filter (FOMC, NFP, CPI)',
      'High-precision backtesting engine with spread modeling',
    ],
    outcome: 'Full production system — live-traded on MT5 with Supabase dashboard monitoring.',
  },
  {
    id: 'v3', label: 'v3', name: 'GoldTrader3', date: 'March 2026',
    badge: 'Experimental', badgeClass: 'badge-exp',
    commits: 13, modules: 8, lines: '~3,200', status: 'Experimental',
    githubUrl: 'https://github.com/pckienuit/GoldTrader3',
    projectKey: 'GoldTrader3',
    tech: [
      { label: 'Python 3.11', type: 'core' }, { label: 'MetaTrader5', type: 'core' },
      { label: 'Deep OOP', type: 'core' },     { label: 'ABC Pattern', type: 'core' },
    ],
    innovations: [
      'Full OOP refactoring — Single Responsibility Principle',
      'Abstract base classes for all strategy modules',
      'Dependency injection for testability',
      'Strict module boundary enforcement',
      'Improved unit-test surface area',
    ],
    outcome: 'Architectural research — how to properly modularize a complex trading system.',
  },
  {
    id: 'v4', label: 'v4', name: 'GoldTrader4', date: 'March 2026',
    badge: 'Experimental', badgeClass: 'badge-exp',
    commits: 6, modules: 5, lines: '~2,100', status: 'Research',
    githubUrl: 'https://github.com/pckienuit/GoldTrader4',
    projectKey: 'GoldTrader4',
    tech: [
      { label: 'Python 3.11', type: 'core' }, { label: 'MetaTrader5', type: 'core' },
      { label: 'scikit-fuzzy', type: 'ml' },  { label: 'scipy', type: 'ml' },
      { label: 'numpy', type: 'core' },
    ],
    innovations: [
      'First introduction of Fuzzy Logic decision-making',
      'Membership function engineering for market states',
      'Defuzzification for risk-size determination',
      'Fuzzy ADX / RSI composite signal processing',
      'Quant math utility library (quant_utils.py)',
    ],
    outcome: 'Proved feasibility of fuzzy logic for trading; laid groundwork for v5 & v6.',
  },
  {
    id: 'v5', label: 'v5', name: 'GoldTrader5', date: 'April 2026',
    badge: 'Advanced', badgeClass: 'badge-research',
    commits: 10, modules: 10, lines: '~4,800', status: 'Research',
    githubUrl: 'https://github.com/pckienuit/GoldTrader5',
    projectKey: 'GoldTrader5',
    tech: [
      { label: 'Python 3.11', type: 'core' }, { label: 'MetaTrader5', type: 'core' },
      { label: 'State Machine', type: 'ml' }, { label: 'scikit-fuzzy', type: 'ml' },
      { label: 'KMeans', type: 'ml' },
    ],
    innovations: [
      'Hierarchical Finite State Machine (FSM) architecture',
      'Fuzzy Brain — multi-input fuzzy decision engine',
      'Cluster-based market regime detection (K-Means)',
      'State transition guard conditions',
      'Unified position lifecycle state management',
    ],
    outcome: 'Demonstrated that FSM architecture produces more deterministic, auditable behavior.',
  },
  {
    id: 'v6', label: 'v6', name: 'GoldTrader6', date: 'May 2026',
    badge: 'Latest Research', badgeClass: 'badge-research',
    commits: 8, modules: 9, lines: '~4,200', status: 'Active Research',
    githubUrl: 'https://github.com/pckienuit/GoldTrader6',
    projectKey: 'GoldTrader6',
    tech: [
      { label: 'Python 3.11', type: 'core' }, { label: 'MetaTrader5', type: 'core' },
      { label: 'ANFIS', type: 'ml' },         { label: 'scikit-fuzzy', type: 'ml' },
      { label: 'scipy', type: 'ml' },         { label: 'numpy', type: 'core' },
    ],
    innovations: [
      'ANFIS — Adaptive Neuro-Fuzzy Inference System for risk',
      'Hybrid neural + fuzzy architecture for SL/TP sizing',
      'Online ANFIS weight adaptation from trade history',
      'Advanced composite indicator engine',
      'Fuzzy ATR-based grid parameter optimization',
    ],
    outcome: 'Latest frontier — exploring neural-fuzzy hybrids for adaptive risk management.',
  },
];

// ── FILE-TYPE HELPERS ──────────────────────────────────
function fileIcon(name) {
  if (name.endsWith('.py'))   return '🐍';
  if (name.endsWith('.md'))   return '📄';
  if (name.endsWith('.json')) return '{}';
  if (name.endsWith('.txt'))  return '📝';
  return '📁';
}

function fileLang(name) {
  if (name.endsWith('.py'))  return 'Python';
  if (name.endsWith('.md'))  return 'Markdown';
  if (name.endsWith('.json'))return 'JSON';
  return 'Text';
}

function fileCategory(name) {
  if (name.endsWith('.py'))   return 'python';
  if (name.endsWith('.md') || name.endsWith('.txt')) return 'docs';
  return 'config';
}

// ── SYNTAX HIGHLIGHTING (Python / Markdown) ─────────────
function escapeHtml(s) {
  return s.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');
}

function highlightPython(raw) {
  // Split into lines to handle comments correctly
  const lines = raw.split('\n');
  const result = lines.map(line => {
    const esc = escapeHtml(line);

    // Full-line comment
    if (/^\s*#/.test(line)) {
      return `<span class="syn-cmt">${esc}</span>`;
    }

    let out = esc;

    // Inline comment (after code) – basic heuristic
    out = out.replace(/(#[^"']*)$/, '<span class="syn-cmt">$1</span>');

    // Triple-quoted strings (simplified)
    out = out.replace(/("""[\s\S]*?"""|'''[\s\S]*?''')/g, '<span class="syn-str">$1</span>');
    // Single/double quoted strings
    out = out.replace(/("(?:[^"\\]|\\.)*?"|'(?:[^'\\]|\\.)*?')/g, '<span class="syn-str">$1</span>');

    // Decorators
    out = out.replace(/(@\w+)/g, '<span class="syn-deco">$1</span>');

    // Keywords
    const kws = /\b(def|class|import|from|return|if|elif|else|for|while|in|not|and|or|is|None|True|False|try|except|finally|with|as|pass|raise|yield|lambda|global|nonlocal|assert|del|break|continue|async|await)\b/g;
    out = out.replace(kws, '<span class="syn-kw">$1</span>');

    // self / cls
    out = out.replace(/\b(self|cls)\b/g, '<span class="syn-self">$1</span>');

    // Numbers
    out = out.replace(/\b(\d+\.?\d*)\b/g, '<span class="syn-num">$1</span>');

    // def funcname / class ClassName
    out = out.replace(/\bdef\s+(<span[^>]*>)*(\w+)/g, (m, sp, fn) =>
      `${m.replace(fn, `<span class="syn-fn">${fn}</span>`)}`);
    out = out.replace(/\bclass\s+(<span[^>]*>)*(\w+)/g, (m, sp, cn) =>
      `${m.replace(cn, `<span class="syn-cls">${cn}</span>`)}`);

    return out;
  });
  return result.join('\n');
}

// ── CODE VIEWER STATE ─────────────────────────────────
let currentProjectKey = null;
let currentFilename   = null;

function buildCodeViewer(containerId, projectKey) {
  const wrap = document.getElementById(containerId);
  if (!wrap) return;

  const hasData = typeof PROJECT_DATA !== 'undefined' && PROJECT_DATA[projectKey];
  const files   = hasData ? Object.keys(PROJECT_DATA[projectKey].files || {}) : [];

  if (!hasData || files.length === 0) {
    wrap.innerHTML = `
      <div class="code-viewer-panel">
        <div class="cv-toolbar">
          <div class="cv-dots"><span class="cv-dot"></span><span class="cv-dot"></span><span class="cv-dot"></span></div>
          <span class="cv-filename">no local data</span>
          <span></span>
        </div>
        <div class="cv-no-data">
          <span class="cv-no-data-icon">📂</span>
          <strong>Source code on GitHub</strong>
          <span>Inline viewer not available for this version.<br>View the full repository on GitHub →</span>
        </div>
      </div>`;
    return;
  }

  // Categorise files
  const pyFiles  = files.filter(f => fileCategory(f) === 'python').sort();
  const docFiles = files.filter(f => fileCategory(f) === 'docs').sort();
  const cfgFiles = files.filter(f => fileCategory(f) === 'config').sort();

  function treeItems(arr) {
    return arr.map(f => `
      <div class="cv-file-item" data-file="${f}" data-proj="${projectKey}" title="${f}">
        <span class="cv-file-icon">${fileIcon(f)}</span>${f}
      </div>`).join('');
  }

  wrap.innerHTML = `
    <div class="code-viewer-panel">
      <div class="cv-toolbar">
        <div class="cv-dots"><span class="cv-dot"></span><span class="cv-dot"></span><span class="cv-dot"></span></div>
        <span class="cv-filename" id="cv-fname-${projectKey}">select a file →</span>
        <span class="cv-lang-badge" id="cv-lang-${projectKey}">—</span>
      </div>
      <div class="cv-body">
        <div class="cv-filetree" id="cv-tree-${projectKey}">
          ${pyFiles.length  ? `<div class="cv-tree-section">Python</div>${treeItems(pyFiles)}`  : ''}
          ${docFiles.length ? `<div class="cv-tree-section">Docs</div>${treeItems(docFiles)}`   : ''}
          ${cfgFiles.length ? `<div class="cv-tree-section">Config</div>${treeItems(cfgFiles)}` : ''}
        </div>
        <div class="cv-code-area" id="cv-code-${projectKey}">
          <div class="cv-empty">
            <span style="font-size:1.5rem;opacity:0.4">⬅</span>
            Select a file from the tree to view its source
          </div>
        </div>
      </div>
    </div>`;

  // Attach click listeners
  wrap.querySelectorAll('.cv-file-item').forEach(el => {
    el.addEventListener('click', () => {
      const proj = el.dataset.proj;
      const file = el.dataset.file;
      openFile(proj, file);
    });
  });

  // Auto-open first .py file
  if (pyFiles.length > 0) openFile(projectKey, pyFiles[0]);
}

function openFile(proj, file) {
  if (!PROJECT_DATA || !PROJECT_DATA[proj]) return;
  const content = PROJECT_DATA[proj].files[file] || '';

  // Update active state in tree
  document.querySelectorAll(`#cv-tree-${proj} .cv-file-item`).forEach(el => {
    el.classList.toggle('active', el.dataset.file === file);
  });

  // Update toolbar
  const fnEl   = document.getElementById(`cv-fname-${proj}`);
  const langEl = document.getElementById(`cv-lang-${proj}`);
  if (fnEl)   fnEl.textContent = file;
  if (langEl) langEl.textContent = fileLang(file);

  // Render code
  const codeArea = document.getElementById(`cv-code-${proj}`);
  if (!codeArea) return;

  const isPython = file.endsWith('.py');
  const html = isPython ? highlightPython(content) : escapeHtml(content);

  // Limit display to first 400 lines for performance
  const lines = html.split('\n');
  const truncated = lines.length > 400;
  const displayed = lines.slice(0, 400).join('\n');

  codeArea.innerHTML = `<pre>${displayed}${truncated
    ? `\n\n<span style="color:#546E7A;font-style:italic">… ${lines.length - 400} more lines — view on GitHub for full source</span>`
    : ''}</pre>`;
}

// ── BUILD EXPLORER ─────────────────────────────────────
function buildExplorer() {
  const root = document.getElementById('explorerRoot');
  if (!root) return;

  // Build tabs
  const tabsHtml = VERSION_META.map((v, i) => `
    <button class="explorer-tab${i === 0 ? ' active' : ''}" data-ver="${v.id}" id="tab-${v.id}">
      ${v.label}
    </button>`).join('');

  // Build panels
  const panelsHtml = VERSION_META.map((v, i) => {
    const chips = v.tech.map(t => `<span class="tech-chip ${t.type}">${t.label}</span>`).join('');
    const innov = v.innovations.map(s => `<li>${s}</li>`).join('');

    return `
      <div class="explorer-panel${i === 0 ? ' active' : ''}" id="panel-${v.id}">

        <div class="version-info-panel">
          <div class="vi-header">
            <span class="badge ${v.badgeClass}">${v.badge}</span>
            <div class="vi-name">${v.name}</div>
            <div class="vi-date">${v.date}</div>
          </div>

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

          <div class="vi-github-btn">
            <a href="${v.githubUrl}" target="_blank" class="btn btn-outline btn-sm" style="width:100%;justify-content:center;">
              ↗ View on GitHub
            </a>
          </div>
        </div>

        <div id="cv-wrap-${v.id}"></div>

      </div>`;
  }).join('');

  root.innerHTML = `
    <div class="explorer-tabs">${tabsHtml}</div>
    <div>${panelsHtml}</div>`;

  // Tab switching
  root.querySelectorAll('.explorer-tab').forEach(tab => {
    tab.addEventListener('click', () => {
      const id = tab.dataset.ver;
      root.querySelectorAll('.explorer-tab').forEach(t => t.classList.remove('active'));
      root.querySelectorAll('.explorer-panel').forEach(p => p.classList.remove('active'));
      tab.classList.add('active');
      document.getElementById(`panel-${id}`).classList.add('active');
      // Lazy build code viewer on first activation
      const wrap = document.getElementById(`cv-wrap-${id}`);
      if (wrap && !wrap.dataset.built) {
        const v = VERSION_META.find(x => x.id === id);
        buildCodeViewer(`cv-wrap-${id}`, v.projectKey);
        wrap.dataset.built = '1';
      }
    });
  });

  // Build the first panel's viewer immediately
  const first = VERSION_META[0];
  buildCodeViewer(`cv-wrap-${first.id}`, first.projectKey);
  document.getElementById(`cv-wrap-${first.id}`).dataset.built = '1';
}

// ── MAIN ───────────────────────────────────────────────
document.addEventListener('DOMContentLoaded', () => {

  // 1. Gold particle canvas
  const canvas = document.getElementById('hero-canvas');
  if (canvas) {
    const ctx = canvas.getContext('2d');
    let W = canvas.width  = window.innerWidth;
    let H = canvas.height = window.innerHeight;
    const particles = [];
    window.addEventListener('resize', () => { W = canvas.width = window.innerWidth; H = canvas.height = window.innerHeight; });
    for (let i = 0; i < 80; i++) {
      particles.push({ x: Math.random()*W, y: Math.random()*H,
        r: Math.random()*1.5+0.3, dx:(Math.random()-0.5)*0.4, dy:(Math.random()-0.5)*0.4, a:Math.random()*0.5+0.1 });
    }
    (function loop() {
      ctx.clearRect(0,0,W,H);
      particles.forEach(p => {
        p.x+=p.dx; p.y+=p.dy;
        if(p.x<0||p.x>W) p.dx*=-1; if(p.y<0||p.y>H) p.dy*=-1;
        ctx.beginPath(); ctx.arc(p.x,p.y,p.r,0,Math.PI*2);
        ctx.fillStyle=`rgba(245,158,11,${p.a})`; ctx.fill();
      });
      for(let i=0;i<particles.length;i++) for(let j=i+1;j<particles.length;j++){
        const dx=particles[i].x-particles[j].x, dy=particles[i].y-particles[j].y;
        const d=Math.sqrt(dx*dx+dy*dy);
        if(d<120){ ctx.beginPath(); ctx.moveTo(particles[i].x,particles[i].y);
          ctx.lineTo(particles[j].x,particles[j].y);
          ctx.strokeStyle=`rgba(245,158,11,${0.08*(1-d/120)})`; ctx.lineWidth=0.5; ctx.stroke(); }
      }
      requestAnimationFrame(loop);
    })();
  }

  // 2. Count-up animation
  const countUp = el => {
    const target = +el.dataset.target, step = Math.ceil(target/40);
    let cur = 0;
    const t = setInterval(() => { cur=Math.min(cur+step,target); el.textContent=cur; if(cur>=target) clearInterval(t); }, 30);
  };

  // 3. Scroll reveal
  const revealObs = new IntersectionObserver(entries => {
    entries.forEach(e => {
      if (e.isIntersecting) {
        e.target.classList.add('visible');
        e.target.querySelectorAll('[data-target]').forEach(countUp);
        revealObs.unobserve(e.target);
      }
    });
  }, { threshold: 0.12 });
  document.querySelectorAll('.reveal').forEach(el => revealObs.observe(el));

  // Hero stats count-up
  const heroObs = new IntersectionObserver(entries => {
    if (entries[0].isIntersecting) { document.querySelectorAll('[data-target]').forEach(countUp); heroObs.disconnect(); }
  }, { threshold: 0.3 });
  const hero = document.getElementById('hero');
  if (hero) heroObs.observe(hero);

  // 4. Radar chart
  const radar = document.getElementById('radar-chart');
  if (radar) {
    const ctx=radar.getContext('2d'), W=radar.width, H=radar.height, cx=W/2, cy=H/2;
    const R=Math.min(cx,cy)-48;
    const labels=['Docs','Coding','Data','Abstract','Backtest','Optimize','PaperTrade'];
    const scores=[0.50,0.70,0.40,0.60,0.70,0.80,0.90];
    const N=labels.length, angle=i=>(Math.PI*2*i)/N-Math.PI/2;
    [0.25,0.5,0.75,1].forEach(f=>{
      ctx.beginPath();
      for(let i=0;i<=N;i++){const a=angle(i);i===0?ctx.moveTo(cx+Math.cos(a)*R*f,cy+Math.sin(a)*R*f):ctx.lineTo(cx+Math.cos(a)*R*f,cy+Math.sin(a)*R*f);}
      ctx.strokeStyle='rgba(51,65,85,0.8)';ctx.lineWidth=1;ctx.stroke();
    });
    ctx.font='11px Space Grotesk,sans-serif';ctx.textAlign='center';ctx.textBaseline='middle';
    labels.forEach((lbl,i)=>{
      const a=angle(i);ctx.beginPath();ctx.moveTo(cx,cy);ctx.lineTo(cx+Math.cos(a)*R,cy+Math.sin(a)*R);
      ctx.strokeStyle='rgba(51,65,85,0.6)';ctx.stroke();
      ctx.fillStyle='#94A3B8';ctx.fillText(lbl,cx+Math.cos(a)*(R+22),cy+Math.sin(a)*(R+22));
    });
    ctx.beginPath();scores.forEach((s,i)=>{const a=angle(i),x=cx+Math.cos(a)*R*s,y=cy+Math.sin(a)*R*s;i===0?ctx.moveTo(x,y):ctx.lineTo(x,y);});
    ctx.closePath();ctx.fillStyle='rgba(245,158,11,0.18)';ctx.fill();ctx.strokeStyle='#F59E0B';ctx.lineWidth=2;ctx.stroke();
    scores.forEach((s,i)=>{const a=angle(i);ctx.beginPath();ctx.arc(cx+Math.cos(a)*R*s,cy+Math.sin(a)*R*s,4,0,Math.PI*2);ctx.fillStyle='#FBBF24';ctx.fill();});
  }

  // 5. Build Version Explorer
  buildExplorer();

  // 6. Reduced motion
  if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
    document.querySelectorAll('.reveal').forEach(el => el.classList.add('visible'));
  }
});
