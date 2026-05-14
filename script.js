// Wait for DOM to load
document.addEventListener('DOMContentLoaded', () => {
    
    // 1. Particle Background Animation for Hero
    const canvas = document.getElementById('hero-canvas');
    if (canvas) {
        const ctx = canvas.getContext('2d');
        let width = canvas.width = window.innerWidth;
        let height = canvas.height = window.innerHeight;
        
        let particles = [];
        
        window.addEventListener('resize', () => {
            width = canvas.width = window.innerWidth;
            height = canvas.height = window.innerHeight;
            initParticles();
        });
        
        class Particle {
            constructor() {
                this.x = Math.random() * width;
                this.y = Math.random() * height;
                this.size = Math.random() * 2 + 0.1;
                this.speedX = Math.random() * 1 - 0.5;
                this.speedY = Math.random() * 1 - 0.5;
                this.color = `rgba(212, 168, 67, ${Math.random() * 0.5 + 0.1})`; // Gold
            }
            
            update() {
                this.x += this.speedX;
                this.y += this.speedY;
                
                if (this.size > 0.2) this.size -= 0.01;
                
                if (this.x < 0 || this.x > width) this.speedX *= -1;
                if (this.y < 0 || this.y > height) this.speedY *= -1;
            }
            
            draw() {
                ctx.fillStyle = this.color;
                ctx.beginPath();
                ctx.arc(this.x, this.y, this.size, 0, Math.PI * 2);
                ctx.fill();
            }
        }
        
        function initParticles() {
            particles = [];
            const particleCount = Math.min(Math.floor(window.innerWidth / 10), 100);
            for (let i = 0; i < particleCount; i++) {
                particles.push(new Particle());
            }
        }
        
        function animateParticles() {
            ctx.clearRect(0, 0, width, height);
            
            for (let i = 0; i < particles.length; i++) {
                particles[i].update();
                particles[i].draw();
                
                // Draw connecting lines
                for (let j = i; j < particles.length; j++) {
                    const dx = particles[i].x - particles[j].x;
                    const dy = particles[i].y - particles[j].y;
                    const distance = Math.sqrt(dx * dx + dy * dy);
                    
                    if (distance < 100) {
                        ctx.beginPath();
                        ctx.strokeStyle = `rgba(212, 168, 67, ${0.1 - distance/1000})`;
                        ctx.lineWidth = 0.5;
                        ctx.moveTo(particles[i].x, particles[i].y);
                        ctx.lineTo(particles[j].x, particles[j].y);
                        ctx.stroke();
                    }
                }
            }
            requestAnimationFrame(animateParticles);
        }
        
        initParticles();
        animateParticles();
    }
    
    // 2. Simple Radar Chart Implementation using Canvas
    const radarCanvas = document.getElementById('radar-chart');
    if (radarCanvas) {
        const ctx = radarCanvas.getContext('2d');
        const centerX = radarCanvas.width / 2;
        const centerY = radarCanvas.height / 2;
        const radius = Math.min(centerX, centerY) - 40;
        
        const data = [
            { label: 'Documentation', value: 0.5 },
            { label: 'Coding', value: 0.7 },
            { label: 'Data', value: 0.4 },
            { label: 'Abstraction', value: 0.6 },
            { label: 'Backtesting', value: 0.7 },
            { label: 'Optimization', value: 0.8 },
            { label: 'Paper Trading', value: 0.9 }
        ];
        
        const numPoints = data.length;
        const angleStep = (Math.PI * 2) / numPoints;
        
        function drawRadar() {
            // Draw background grid
            ctx.strokeStyle = '#374151'; // border-color
            ctx.lineWidth = 1;
            
            for (let i = 1; i <= 5; i++) {
                const r = (radius / 5) * i;
                ctx.beginPath();
                for (let j = 0; j <= numPoints; j++) {
                    const angle = j * angleStep - Math.PI / 2;
                    const x = centerX + Math.cos(angle) * r;
                    const y = centerY + Math.sin(angle) * r;
                    if (j === 0) ctx.moveTo(x, y);
                    else ctx.lineTo(x, y);
                }
                ctx.stroke();
            }
            
            // Draw axes and labels
            ctx.fillStyle = '#9ca3af'; // text-muted
            ctx.font = '12px JetBrains Mono';
            ctx.textAlign = 'center';
            ctx.textBaseline = 'middle';
            
            for (let i = 0; i < numPoints; i++) {
                const angle = i * angleStep - Math.PI / 2;
                
                // Axis line
                ctx.beginPath();
                ctx.moveTo(centerX, centerY);
                ctx.lineTo(centerX + Math.cos(angle) * radius, centerY + Math.sin(angle) * radius);
                ctx.stroke();
                
                // Label
                const labelX = centerX + Math.cos(angle) * (radius + 20);
                const labelY = centerY + Math.sin(angle) * (radius + 20);
                
                // Adjust text alignment based on position
                if (Math.cos(angle) > 0.1) ctx.textAlign = 'left';
                else if (Math.cos(angle) < -0.1) ctx.textAlign = 'right';
                else ctx.textAlign = 'center';
                
                ctx.fillText(data[i].label, labelX, labelY);
            }
            
            // Draw data polygon
            ctx.fillStyle = 'rgba(212, 168, 67, 0.4)'; // accent-gold with opacity
            ctx.strokeStyle = '#d4a843'; // accent-gold
            ctx.lineWidth = 2;
            
            ctx.beginPath();
            for (let i = 0; i < numPoints; i++) {
                const angle = i * angleStep - Math.PI / 2;
                const r = radius * data[i].value;
                const x = centerX + Math.cos(angle) * r;
                const y = centerY + Math.sin(angle) * r;
                
                if (i === 0) ctx.moveTo(x, y);
                else ctx.lineTo(x, y);
            }
            ctx.closePath();
            ctx.fill();
            ctx.stroke();
            
            // Draw data points
            ctx.fillStyle = '#22d3ee'; // accent-cyan
            for (let i = 0; i < numPoints; i++) {
                const angle = i * angleStep - Math.PI / 2;
                const r = radius * data[i].value;
                const x = centerX + Math.cos(angle) * r;
                const y = centerY + Math.sin(angle) * r;
                
                ctx.beginPath();
                ctx.arc(x, y, 4, 0, Math.PI * 2);
                ctx.fill();
            }
        }
        
        drawRadar();
    }
    
    // 3. Reveal elements on scroll
    const observerOptions = {
        root: null,
        rootMargin: '0px',
        threshold: 0.1
    };
    
    const observer = new IntersectionObserver((entries, observer) => {
        entries.forEach(entry => {
            if (entry.isIntersecting) {
                entry.target.style.opacity = '1';
                entry.target.style.transform = 'translateY(0)';
                observer.unobserve(entry.target);
            }
        });
    }, observerOptions);
    
    // Apply starting styles to elements and observe them
    document.querySelectorAll('.timeline-card, .arch-visual, .highlight-card, .repo-card').forEach(el => {
        el.style.opacity = '0';
        el.style.transform = 'translateY(20px)';
        el.style.transition = 'opacity 0.5s ease-out, transform 0.5s ease-out';
        observer.observe(el);
    });
});
