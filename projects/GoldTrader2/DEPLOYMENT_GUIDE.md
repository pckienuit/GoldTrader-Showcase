# 🚀 GoldTrader2 Dashboard Deployment Guide

## 📋 Tổng quan

Dashboard GoldTrader2 là Vite + React app, có thể deploy lên nhiều nền tảng khác nhau.

---

## ✅ Option 1: Vercel (Khuyến nghị - Dễ nhất)

### Tại sao chọn Vercel?
- ✅ **Miễn phí** cho personal projects
- ✅ **Auto-deploy** từ GitHub
- ✅ **HTTPS** tự động
- ✅ **Fast CDN** globally
- ✅ **Zero config** cho Vite projects

### Bước thực hiện:

1. **Truy cập Vercel**
   ```
   https://vercel.com
   ```

2. **Import từ GitHub**
   - Click "New Project"
   - Chọn repository: `pckienuit/GoldTrader2`
   - Framework Preset: **Vite** (tự động detect)
   - Root Directory: `dashboard`

3. **Cấu hình Environment Variables**
   Trong Project Settings > Environment Variables, thêm:
   ```
   VITE_SUPABASE_URL = <your_supabase_url>
   VITE_SUPABASE_ANON_KEY = <your_supabase_anon_key>
   ```

4. **Deploy!**
   - Click "Deploy"
   - Dashboard sẽ live trong ~2 phút
   - URL: `https://goldtrader2.vercel.app` (hoặc custom domain)

### Auto-Deploy từ GitHub
Mỗi khi push lên GitHub branch `main`:
- Vercel tự động build và deploy
- Preview URLs cho mỗi Pull Request

---

## ✅ Option 2: Netlify (Cũng dễ)

### Bước thực hiện:

1. **Truy cập Netlify**
   ```
   https://app.netlify.com
   ```

2. **New site from Git**
   - Connect GitHub
   - Chọn repo: `pckienuit/GoldTrader2`
   - Base directory: `dashboard`
   - Build command: `npm run build`
   - Publish directory: `dashboard/dist`

3. **Environment Variables**
   In Site Settings > Environment variables:
   ```
   VITE_SUPABASE_URL
   VITE_SUPABASE_ANON_KEY
   ```

4. **Deploy!**
   - URL: `https://goldtrader2.netlify.app`

---

## ⚙️ Option 3: GitHub Pages (Cần setup thêm)

### Chuẩn bị:

1. **Update `vite.config.ts`**
   ```typescript
   export default defineConfig({
     plugins: [react()],
     base: '/GoldTrader2/', // Tên repo của bạn
   })
   ```

2. **Cài đặt gh-pages**
   ```bash
   cd dashboard
   npm install --save-dev gh-pages
   ```

3. **Thêm scripts vào `package.json`**
   ```json
   {
     "scripts": {
       "predeploy": "npm run build",
       "deploy": "gh-pages -d dist"
     }
   }
   ```

4. **Deploy**
   ```bash
   npm run deploy
   ```

5. **Cấu hình GitHub Repository**
   - Settings > Pages
   - Source: Deploy from branch `gh-pages`
   - URL: `https://pckienuit.github.io/GoldTrader2`

### ⚠️ Lưu ý cho GitHub Pages:
- **Không thể set Environment Variables** -> Phải hardcode Supabase config (không khuyến nghị cho production)
- Hoặc dùng public read-only keys

---

## 🔐 Bảo mật Environment Variables

### ❌ KHÔNG BAO GIỜ commit file `.env` lên Git!

Kiểm tra `.gitignore` đã có:
```gitignore
dashboard/.env
dashboard/.env.local
```

### ✅ Cách quản lý:

**Local development:**
```bash
cd dashboard
cp .env.example .env
# Edit .env với keys thật
```

**Production (Vercel/Netlify):**
- Set qua UI dashboard
- Keys được encrypt

---

## 📊 So sánh Platforms

| Feature | Vercel | Netlify | GitHub Pages |
|---------|--------|---------|--------------|
| **Miễn phí** | ✅ | ✅ | ✅ |
| **Auto-deploy** | ✅ | ✅ | ⚠️ Manual |
| **Env Variables** | ✅ | ✅ | ❌ |
| **HTTPS** | ✅ | ✅ | ✅ |
| **Custom Domain** | ✅ | ✅ | ✅ |
| **Setup dễ** | ⭐⭐⭐ | ⭐⭐⭐ | ⭐ |
| **CDN Speed** | ⭐⭐⭐ | ⭐⭐⭐ | ⭐⭐ |

---

## 🎯 Khuyến nghị

### Cho GoldTrader2 Dashboard:
**-> Dùng Vercel hoặc Netlify**

**Lý do:**
1. ✅ Support Supabase environment variables
2. ✅ Zero config cho Vite
3. ✅ Auto-deploy từ GitHub
4. ✅ Preview deployments cho testing
5. ✅ Analytics built-in

---

## 📱 Kiểm tra Mobile Responsive

Sau khi deploy, test trên:
- iPhone (Safari)
- Android (Chrome)
- Tablet (iPad)

Tools:
- Chrome DevTools (F12 > Device Toolbar)
- BrowserStack
- Real devices

---

## 🔄 Workflow sau khi deploy

```bash
# 1. Code changes locally
git add .
git commit -m "Fix: improve mobile layout"

# 2. Push lên GitHub
git push origin main

# 3. Vercel/Netlify tự động deploy (1-2 phút)

# 4. Check live site
# https://goldtrader2.vercel.app
```

---

## 🐛 Troubleshooting

### Build fails
```bash
# Local test
cd dashboard
npm run build

# Nếu lỗi, fix rồi commit
```

### Environment variables không hoạt động
- Kiểm tra prefix: `VITE_` (bắt buộc cho Vite)
- Redeploy sau khi thêm env vars
- Check browser console: `import.meta.env.VITE_SUPABASE_URL`

### 404 on refresh
- Vercel/Netlify: Đã có rewrite rules (OK)
- GitHub Pages: Cần thêm `404.html` = `index.html`

---

## 📞 Support

Nếu gặp vấn đề:
1. Check build logs trong platform dashboard
2. Test local: `npm run build && npm run preview`
3. Verify environment variables
4. Check browser console for errors

---

**Khuyến nghị cuối cùng:** Deploy lên **Vercel** ngay bây giờ, chỉ mất 5 phút! 🚀
