document.addEventListener('DOMContentLoaded', () => {

  // 1. Gold particle canvas
  const canvas = document.getElementById('hero-canvas');
  if (canvas) {
    const ctx = canvas.getContext('2d');
    let W = canvas.width = window.innerWidth;
    let H = canvas.height = window.innerHeight;
    const particles = [];

    const resize = () => { W = canvas.width = window.innerWidth; H = canvas.height = window.innerHeight; };
    window.addEventListener('resize', resize);

    for (let i = 0; i < 80; i++) {
      particles.push({
        x: Math.random() * W, y: Math.random() * H,
        r: Math.random() * 1.5 + 0.3,
        dx: (Math.random() - 0.5) * 0.4,
        dy: (Math.random() - 0.5) * 0.4,
        a: Math.random() * 0.5 + 0.1,
      });
    }

    (function loop() {
      ctx.clearRect(0, 0, W, H);
      particles.forEach(p => {
        p.x += p.dx; p.y += p.dy;
        if (p.x < 0 || p.x > W) p.dx *= -1;
        if (p.y < 0 || p.y > H) p.dy *= -1;
        ctx.beginPath();
        ctx.arc(p.x, p.y, p.r, 0, Math.PI * 2);
        ctx.fillStyle = `rgba(245,158,11,${p.a})`;
        ctx.fill();
      });
      // Draw connecting lines between close particles
      for (let i = 0; i < particles.length; i++) {
        for (let j = i + 1; j < particles.length; j++) {
          const dx = particles[i].x - particles[j].x;
          const dy = particles[i].y - particles[j].y;
          const dist = Math.sqrt(dx * dx + dy * dy);
          if (dist < 120) {
            ctx.beginPath();
            ctx.moveTo(particles[i].x, particles[i].y);
            ctx.lineTo(particles[j].x, particles[j].y);
            ctx.strokeStyle = `rgba(245,158,11,${0.08 * (1 - dist / 120)})`;
            ctx.lineWidth = 0.5;
            ctx.stroke();
          }
        }
      }
      requestAnimationFrame(loop);
    })();
  }

  // 2. Count-up animation for stats
  const countEls = document.querySelectorAll('[data-target]');
  const countUp = (el) => {
    const target = +el.dataset.target;
    let current = 0;
    const step = Math.ceil(target / 40);
    const timer = setInterval(() => {
      current = Math.min(current + step, target);
      el.textContent = current;
      if (current >= target) clearInterval(timer);
    }, 30);
  };

  // 3. Scroll reveal
  const revealObserver = new IntersectionObserver((entries) => {
    entries.forEach(entry => {
      if (entry.isIntersecting) {
        entry.target.classList.add('visible');
        revealObserver.unobserve(entry.target);
        // trigger count-up if inside a stat
        entry.target.querySelectorAll('[data-target]').forEach(countUp);
      }
    });
  }, { threshold: 0.12 });

  document.querySelectorAll('.reveal').forEach(el => revealObserver.observe(el));

  // trigger count-up for hero stats when hero loads
  const heroSection = document.getElementById('hero');
  if (heroSection) {
    const heroObserver = new IntersectionObserver((entries) => {
      if (entries[0].isIntersecting) {
        document.querySelectorAll('[data-target]').forEach(countUp);
        heroObserver.disconnect();
      }
    }, { threshold: 0.3 });
    heroObserver.observe(heroSection);
  }

  // 4. Radar chart (canvas, no library)
  const radar = document.getElementById('radar-chart');
  if (radar) {
    const ctx = radar.getContext('2d');
    const W = radar.width, H = radar.height;
    const cx = W / 2, cy = H / 2;
    const R = Math.min(cx, cy) - 48;
    const labels = ['Docs', 'Coding', 'Data', 'Abstract', 'Backtest', 'Optimize', 'PaperTrade'];
    const scores = [0.50, 0.70, 0.40, 0.60, 0.70, 0.80, 0.90];
    const N = labels.length;
    const angle = (i) => (Math.PI * 2 * i) / N - Math.PI / 2;

    // grid rings
    [0.25, 0.5, 0.75, 1].forEach(frac => {
      ctx.beginPath();
      for (let i = 0; i <= N; i++) {
        const a = angle(i);
        const x = cx + Math.cos(a) * R * frac;
        const y = cy + Math.sin(a) * R * frac;
        i === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y);
      }
      ctx.strokeStyle = 'rgba(51,65,85,0.8)';
      ctx.lineWidth = 1;
      ctx.stroke();
    });

    // axes + labels
    ctx.font = '11px Space Grotesk, sans-serif';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    labels.forEach((lbl, i) => {
      const a = angle(i);
      ctx.beginPath();
      ctx.moveTo(cx, cy);
      ctx.lineTo(cx + Math.cos(a) * R, cy + Math.sin(a) * R);
      ctx.strokeStyle = 'rgba(51,65,85,0.6)';
      ctx.stroke();
      const lx = cx + Math.cos(a) * (R + 22);
      const ly = cy + Math.sin(a) * (R + 22);
      ctx.fillStyle = '#94A3B8';
      ctx.fillText(lbl, lx, ly);
    });

    // data polygon
    ctx.beginPath();
    scores.forEach((s, i) => {
      const a = angle(i);
      const x = cx + Math.cos(a) * R * s;
      const y = cy + Math.sin(a) * R * s;
      i === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y);
    });
    ctx.closePath();
    ctx.fillStyle = 'rgba(245,158,11,0.18)';
    ctx.fill();
    ctx.strokeStyle = '#F59E0B';
    ctx.lineWidth = 2;
    ctx.stroke();

    // dots
    scores.forEach((s, i) => {
      const a = angle(i);
      ctx.beginPath();
      ctx.arc(cx + Math.cos(a) * R * s, cy + Math.sin(a) * R * s, 4, 0, Math.PI * 2);
      ctx.fillStyle = '#FBBF24';
      ctx.fill();
    });
  }

  // 5. Respect prefers-reduced-motion
  if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
    document.querySelectorAll('.reveal').forEach(el => el.classList.add('visible'));
  }
});

// === MODAL LOGIC ===
let currentProject = null;

window.openProject = function(projectName) {
  if (!window.PROJECT_DATA || !window.PROJECT_DATA[projectName]) {
    alert("Code for this version is not available locally.");
    return;
  }
  
  currentProject = projectName;
  const modal = document.getElementById('code-modal');
  const title = document.getElementById('modal-title');
  const fileList = document.getElementById('file-list');
  const content = document.getElementById('modal-content');
  
  title.textContent = projectName + " Source";
  fileList.innerHTML = '';
  content.innerHTML = '<div class="markdown-body text-center text-muted" style="margin-top: 2rem;">Select a file from the sidebar to view its contents.</div>';
  
  const files = window.PROJECT_DATA[projectName].files;
  const fileNames = Object.keys(files).sort();
  
  fileNames.forEach(fileName => {
    const li = document.createElement('li');
    li.className = 'file-item';
    
    // Simple icon logic
    let icon = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M13 2H6a2 2 0 00-2 2v16a2 2 0 002 2h12a2 2 0 002-2V9z"></path><polyline points="13 2 13 9 20 9"></polyline></svg>';
    if (fileName.endsWith('.py')) icon = '<span style="color:#38BDF8;font-weight:bold;font-size:10px;">PY</span>';
    else if (fileName.endsWith('.md')) icon = '<span style="color:#F59E0B;font-weight:bold;font-size:10px;">MD</span>';
    
    li.innerHTML = icon + ' ' + fileName;
    li.onclick = () => {
      document.querySelectorAll('.file-item').forEach(el => el.classList.remove('active'));
      li.classList.add('active');
      viewFile(projectName, fileName);
    };
    fileList.appendChild(li);
  });
  
  modal.classList.add('show');
  document.body.style.overflow = 'hidden';
};

window.closeModal = function() {
  const modal = document.getElementById('code-modal');
  modal.classList.remove('show');
  document.body.style.overflow = '';
};

function viewFile(projectName, fileName) {
  const contentDiv = document.getElementById('modal-content');
  const content = window.PROJECT_DATA[projectName].files[fileName];
  
  if (fileName.endsWith('.md')) {
    contentDiv.innerHTML = '<div class="markdown-body">' + marked.parse(content) + '</div>';
  } else {
    // Escape HTML
    const escaped = content.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
    const langClass = fileName.endsWith('.py') ? 'language-python' : 'language-markup';
    contentDiv.innerHTML = '<pre><code class="' + langClass + '">' + escaped + '</code></pre>';
    // Trigger Prism highlight
    Prism.highlightAllUnder(contentDiv);
  }
}
