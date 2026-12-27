import { useEffect, useState } from 'react'

const APP = 'Kalam Pay Gateway'
type User = { id:number; name:string; username:string; email:string; is_admin:boolean; is_disabled:boolean }
type Order = any

function token(){ return localStorage.getItem('kpg_token') || '' }
async function api(path:string, opts:any={}){
  const res = await fetch(path, { ...opts, headers:{ 'Content-Type':'application/json',
    ...(token()?{Authorization:`Bearer ${token()}`}:{}), ...(opts.headers||{}) } })
  const data = await res.json().catch(()=>({}))
  if(!res.ok) throw new Error(data.detail || 'Something went wrong')
  return data
}
function usePath(){
  const [path,setPath]=useState(location.pathname)
  useEffect(()=>{ const f=()=>setPath(location.pathname); addEventListener('popstate',f); return ()=>removeEventListener('popstate',f)},[])
  const nav=(p:string)=>{ history.pushState(null,'',p); setPath(p); scrollTo(0,0) }
  return {path,nav}
}
const inr=(n:number)=>'₹'+Number(n||0).toLocaleString('en-IN',{minimumFractionDigits:2})
function StatusBadge({s}:{s:string}){
  const c = s==='SUCCESS'?'bg-green-500/25 text-green-300':s==='PENDING'?'bg-yellow-500/25 text-yellow-300':
            s==='EXPIRED'?'bg-red-500/25 text-red-300':'bg-white/15 text-white/80'
  return <span className={`badge ${c}`}>{s}</span>
}
function Err({e}:{e:string}){ return e?<div className="glass p-3 text-red-300 text-sm mb-4" style={{borderColor:'rgba(248,113,113,.5)'}}>{e}</div>:null }
function Ok({e}:{e:string}){ return e?<div className="glass p-3 text-green-300 text-sm mb-4" style={{borderColor:'rgba(74,222,128,.5)'}}>{e}</div>:null }

export default function App(){
  const {path,nav}=usePath()
  const [user,setUser]=useState<User|null>(null)
  useEffect(()=>{ if(token()) api('/api/auth/me').then(d=>setUser(d.user)).catch(()=>{localStorage.removeItem('kpg_token')}) },[])
  const logout=()=>{ localStorage.removeItem('kpg_token'); setUser(null); nav('/') }
  const payMatch=path.match(/^\/pay\/(.+)$/)
  const appPages=['/dashboard','/orders','/settings','/api-keys','/webhooks','/admin']
  return <div className="min-h-screen">
    <div className="bg-scene"><div className="orb" style={{width:340,height:340,background:'#2563eb',top:-80,left:-60}}/>
      <div className="orb" style={{width:280,height:280,background:'#eab308',top:40,right:-70,animationDelay:'-4s'}}/>
      <div className="orb" style={{width:300,height:300,background:'#16a34a',bottom:-110,left:'40%',animationDelay:'-8s'}}/></div>
    {!payMatch && <header className="max-w-7xl mx-auto px-4 py-4 flex items-center justify-between gap-3 flex-wrap">
      <button onClick={()=>nav('/')} className="text-left">
        <div className="text-xl font-black">💎 <span className="grad-text">{APP}</span></div>
        <div className="text-[11px] text-indigo-200/80">UPI payments • Auto verification • API</div></button>
      <nav className="flex gap-2 flex-wrap text-sm">
        <button className="btn btn-ghost !py-2" onClick={()=>nav('/docs')}>API Docs</button>
        {user ? <>
          <button className="btn btn-ghost !py-2" onClick={()=>nav('/dashboard')}>Dashboard</button>
          <button className="btn btn-ghost !py-2" onClick={()=>nav('/orders')}>Orders</button>
          <button className="btn btn-ghost !py-2" onClick={()=>nav('/settings')}>Settings</button>
          <button className="btn btn-ghost !py-2" onClick={()=>nav('/api-keys')}>API Keys</button>
          <button className="btn btn-ghost !py-2" onClick={()=>nav('/webhooks')}>Webhooks</button>
          {user.is_admin && <button className="btn btn-gold !py-2" onClick={()=>nav('/admin')}>Admin</button>}
          <button className="btn btn-red !py-2" onClick={logout}>Logout</button>
        </> : <>
          <button className="btn btn-ghost !py-2" onClick={()=>nav('/login')}>Login</button>
          <button className="btn btn-gold !py-2" onClick={()=>nav('/register')}>Get Started Free</button>
        </>}
      </nav></header>}
    <main className="max-w-7xl mx-auto px-4 pb-16">
      {payMatch ? <PayPage id={decodeURIComponent(payMatch[1])}/>
      : path==='/login' ? <AuthPage mode="login" nav={nav} setUser={setUser}/>
      : path==='/register' ? <AuthPage mode="register" nav={nav} setUser={setUser}/>
      : path==='/docs' ? <DocsPage/>
      : path==='/terms' ? <TermsPage/>
      : path==='/privacy' ? <PrivacyPage/>
      : appPages.includes(path) ? (user ? (
          path==='/dashboard'?<Dashboard nav={nav}/>:
          path==='/orders'?<OrdersPage/>:
          path==='/settings'?<SettingsPage user={user} setUser={setUser} nav={nav}/>:
          path==='/api-keys'?<ApiKeysPage/>:
          path==='/webhooks'?<WebhooksPage/>:<AdminPage/>
        ) : <div className="glass p-8 text-center mt-10"><p className="mb-4">Please login first.</p>
              <button className="btn btn-primary" onClick={()=>nav('/login')}>Login</button></div>)
      : <Landing nav={nav} user={user}/>}
    </main>
    {!payMatch && <footer className="max-w-7xl mx-auto px-4 pb-10 text-sm text-indigo-200/80">
      <div className="glass p-5 flex flex-wrap gap-4 justify-between">
        <div>© {new Date().getFullYear()} {APP}. Independent tool — not affiliated with FamPay, Google, NPCI or any bank.
          Payments go directly to each user's own UPI ID.</div>
        <div className="flex gap-4"><button onClick={()=>nav('/terms')} className="underline">Terms</button>
          <button onClick={()=>nav('/privacy')} className="underline">Privacy</button>
          <button onClick={()=>nav('/docs')} className="underline">API Docs</button></div>
      </div></footer>}
  </div>
}

function Landing({nav,user}:{nav:(p:string)=>void;user:User|null}){
  const features=[
    ['⚡ Auto Verification','Payment-notification emails in your Gmail are checked automatically. Matched payments become SUCCESS in seconds — no manual approval.'],
    ['📱 UPI QR Checkout','Every order gets a clean payment page with QR code, exact payable amount, countdown and live status.'],
    ['🔑 Simple API','One POST /api/create-order call from your website, bot or app. API key stays in the header, never in the URL.'],
    ['🔔 Signed Webhooks','Get an HMAC-signed webhook the moment payment succeeds, with automatic retries.'],
    ['🛡️ Your Money, Your UPI','Payments go directly to your own UPI ID. We never hold your money.'],
    ['👥 Multi-User Ready','Register, connect your UPI + Gmail, create an API key and start accepting payments.']]
  const faqs=[
    ['How does auto verification work?','You connect the Gmail that receives your UPI/FamPay credit emails. Our worker reads only recent payment-notification emails, matches the exact unique payable amount, and marks the order SUCCESS. One payment can never verify two orders.'],
    ['Why is the payable amount slightly different?','A few paise are added (e.g. ₹100 becomes ₹100.01) so each pending order has a unique amount. That makes email matching exact and safe. The customer sees the exact payable amount on the QR page.'],
    ['Do you hold my money?','No. Customers pay directly to your UPI ID. This is a verification + checkout tool, not a bank or settlement service.'],
    ['Is email verification a guarantee?','No. It depends on payment-notification emails arriving. Always test with a small amount first, and check your UPI app for important payments.']]
  return <div>
    <section className="text-center py-14">
      <div className="badge bg-blue-500/25 text-blue-200 mb-4">FREE PLAN • NO SETUP FEE</div>
      <h1 className="text-4xl md:text-6xl font-black leading-tight">Accept UPI Payments<br/><span className="grad-text">Verified Automatically</span></h1>
      <p className="mt-5 text-indigo-100/90 max-w-2xl mx-auto">Create payment orders from your website or Telegram bot, show a QR checkout page,
        and get instant SUCCESS + webhook when the customer pays — money lands directly in your own UPI account.</p>
      <div className="mt-8 flex gap-3 justify-center flex-wrap">
        <button className="btn btn-gold text-lg" onClick={()=>nav(user?'/dashboard':'/register')}>{user?'Open Dashboard':'Create Free Account'}</button>
        <button className="btn btn-ghost text-lg" onClick={()=>nav('/docs')}>View API Docs</button>
      </div>
    </section>
    <section className="grid md:grid-cols-3 gap-4">
      {features.map(([t,d])=><div key={t} className="glass p-6"><h3 className="font-bold text-lg mb-2">{t}</h3><p className="text-indigo-100/85 text-sm">{d}</p></div>)}
    </section>
    <section className="glass p-6 md:p-8 mt-8">
      <h2 className="text-2xl font-black mb-5">How it works</h2>
      <div className="grid md:grid-cols-4 gap-4 text-sm">
        {[['1. Register','Create your free account.'],['2. Connect','Add your UPI ID + Gmail (App Password).'],
          ['3. Create order','Call the API, get a payment link + QR.'],['4. Get paid','Customer pays, order turns SUCCESS, webhook fires.']]
          .map(([t,d])=><div key={t} className="rounded-2xl bg-white/5 border border-white/10 p-4"><b>{t}</b><p className="text-indigo-100/85 mt-1">{d}</p></div>)}
      </div>
      <pre className="code mt-6">{`curl -X POST https://your-domain.com/api/create-order \\
  -H "X-Api-Key: YOUR_API_KEY" -H "Content-Type: application/json" \\
  -d '{"amount": 100, "customer_name": "Ravi", "redirect_url": "https://your-site.com/thanks"}'`}</pre>
    </section>
    <section className="grid md:grid-cols-2 gap-4 mt-8">
      <div className="glass p-6 md:p-8">
        <h2 className="text-2xl font-black">Pricing</h2>
        <div className="mt-4 rounded-2xl border border-yellow-400/40 bg-yellow-400/10 p-5">
          <div className="text-3xl font-black">Free <span className="text-base text-indigo-200">plan</span></div>
          <ul className="text-sm mt-3 space-y-1 text-indigo-100/90">
            <li>✅ Unlimited orders</li><li>✅ QR checkout pages</li><li>✅ Gmail auto-verification</li>
            <li>✅ API keys + signed webhooks</li><li>✅ Money goes directly to your UPI</li></ul>
        </div>
      </div>
      <div className="glass p-6 md:p-8">
        <h2 className="text-2xl font-black mb-4">FAQ</h2>
        {faqs.map(([q,a])=><details key={q} className="mb-3 rounded-xl bg-white/5 border border-white/10 p-4">
          <summary className="font-bold cursor-pointer">{q}</summary><p className="text-sm text-indigo-100/85 mt-2">{a}</p></details>)}
      </div>
    </section>
    <p className="text-xs text-indigo-200/70 mt-8 text-center">Disclaimer: {APP} is an independent tool and is not affiliated with FamPay, Google, NPCI or any bank.
      Automatic verification depends on payment-notification emails and is not a bank/UPI settlement guarantee.</p>
  </div>
}

function AuthPage({mode,nav,setUser}:{mode:string;nav:(p:string)=>void;setUser:(u:User)=>void}){
  const [form,setForm]=useState({name:'',username:'',email:'',password:'',accept_terms:false})
  const [err,setErr]=useState(''); const [busy,setBusy]=useState(false)
  const submit=async(e:any)=>{ e.preventDefault(); setBusy(true); setErr('')
    try{ const d=await api(`/api/auth/${mode}`,{method:'POST',body:JSON.stringify(form)})
      localStorage.setItem('kpg_token',d.token); setUser(d.user); nav('/dashboard')
    }catch(ex:any){ setErr(ex.message) } setBusy(false) }
  const f=(k:string)=>(e:any)=>setForm({...form,[k]:e.target.type==='checkbox'?e.target.checked:e.target.value})
  return <div className="max-w-md mx-auto mt-10 glass p-7">
    <h1 className="text-2xl font-black mb-1">{mode==='register'?'Create your account':'Welcome back'}</h1>
    <p className="text-sm text-indigo-200/85 mb-5">{mode==='register'?'Free forever plan. Set up in 2 minutes.':'Login to your gateway dashboard.'}</p>
    <Err e={err}/>
    <form onSubmit={submit} className="space-y-4">
      {mode==='register' && <><div><label className="label">Full name</label><input className="input" value={form.name} onChange={f('name')} required/></div>
      <div><label className="label">Username</label><input className="input" value={form.username} onChange={f('username')} required placeholder="kalam_store"/></div></>}
      <div><label className="label">Email</label><input className="input" type="email" value={form.email} onChange={f('email')} required/></div>
      <div><label className="label">Password</label><input className="input" type="password" value={form.password} onChange={f('password')} required/></div>
      {mode==='register' && <label className="flex gap-2 text-sm text-indigo-100/90">
        <input type="checkbox" checked={form.accept_terms} onChange={f('accept_terms')} className="mt-1"/>
        <span>I accept the Terms & Privacy Policy. If I am under 18, I have parent/legal-guardian guidance, supervision and consent to use this service.</span></label>}
      <button className="btn btn-primary w-full" disabled={busy}>{busy?'Please wait…':mode==='register'?'Create Account':'Login'}</button>
    </form>
    <p className="text-sm mt-4 text-center">{mode==='register'
      ?<>Already have an account? <button className="underline font-bold" onClick={()=>nav('/login')}>Login</button></>
      :<>New here? <button className="underline font-bold" onClick={()=>nav('/register')}>Create account</button></>}</p>
  </div>
}

function Dashboard({nav}:{nav:(p:string)=>void}){
  const [data,setData]=useState<any>(null); const [err,setErr]=useState(''); const [amount,setAmount]=useState('10')
  useEffect(()=>{ api('/api/dashboard').then(setData).catch((e:any)=>setErr(e.message)) },[])
  const testOrder=async()=>{ try{ const o=await api('/api/test-order',{method:'POST',body:JSON.stringify({amount:Number(amount)})})
    location.href=o.payment_url }catch(e:any){ setErr(e.message) } }
  if(!data) return <div className="glass p-8 mt-8"><Err e={err}/>Loading dashboard…</div>
  const s=data.stats, setup=data.setup
  const cards=[['Today Orders',s.today_orders,'#60a5fa'],['Total Orders',s.total_orders,'#facc15'],
               ['Success Amount',inr(s.success_amount),'#4ade80'],['Success Rate',s.success_rate+'%','#fb7185'],['Pending',s.pending,'#c084fc']]
  const steps:[string,boolean,string][]=[['Set UPI ID',setup.upi_set,'/settings'],['Connect Gmail',setup.gmail_connected,'/settings'],
    ['Enable auto-verification',setup.auto_verify,'/settings'],['Create API key',setup.api_key_created,'/api-keys'],['Set webhook URL',setup.webhook_set,'/settings']]
  return <div className="mt-6"><Err e={err}/>
    <h1 className="text-3xl font-black mb-5">Dashboard</h1>
    <div className="grid grid-cols-2 md:grid-cols-5 gap-4">
      {cards.map(([t,v,c])=><div key={t as string} className="glass p-5"><div className="text-sm text-indigo-200">{t}</div>
        <div className="text-2xl font-black mt-1" style={{color:c as string}}>{v}</div></div>)}
    </div>
    <div className="grid md:grid-cols-2 gap-4 mt-4">
      <div className="glass p-6"><h2 className="font-black text-lg mb-4">Setup checklist</h2>
        {steps.map(([t,done,link])=><button key={t} onClick={()=>nav(link)} className="w-full flex justify-between py-2 border-b border-white/10 text-left">
          <span>{done?'✅':'⬜'} {t}</span><span className="text-indigo-300 text-sm">{done?'Done':'Set up →'}</span></button>)}
        <div className="flex gap-2 mt-5"><input className="input" type="number" min="1" value={amount} onChange={e=>setAmount(e.target.value)}/>
          <button className="btn btn-green whitespace-nowrap" onClick={testOrder}>Create Test Order</button></div>
        <p className="text-xs text-indigo-200/75 mt-2">Test with a small amount first. Payable amount adds a few paise for exact matching.</p>
      </div>
      <div className="glass p-6"><h2 className="font-black text-lg mb-4">Recent orders</h2>
        {data.recent_orders.length===0?<p className="text-indigo-200/85 text-sm">No orders yet. Create a test order to see the checkout page.</p>:
        data.recent_orders.map((o:Order)=><div key={o.order_id} className="flex justify-between py-2 border-b border-white/10 text-sm">
          <span>{inr(o.payable_amount)}<span className="text-indigo-300"> · {o.customer_name||'—'}</span></span><StatusBadge s={o.status}/></div>)}
        <button className="btn btn-ghost mt-4" onClick={()=>nav('/orders')}>View all orders</button>
      </div>
    </div></div>
}

function OrdersPage(){
  const [rows,setRows]=useState<Order[]>([]); const [status,setStatus]=useState(''); const [q,setQ]=useState('')
  const [page,setPage]=useState(1); const [pages,setPages]=useState(1); const [detail,setDetail]=useState<any>(null); const [err,setErr]=useState('')
  const load=()=>{ api(`/api/orders?status=${status}&q=${encodeURIComponent(q)}&page=${page}`)
    .then(d=>{setRows(d.orders);setPages(d.pages)}).catch((e:any)=>setErr(e.message)) }
  useEffect(load,[status,page])
  const exportCsv=async()=>{ const res=await fetch('/api/orders/export.csv',{headers:{Authorization:`Bearer ${token()}`}})
    const blob=await res.blob(); const a=document.createElement('a'); a.href=URL.createObjectURL(blob); a.download='orders.csv'; a.click() }
  return <div className="mt-6"><Err e={err}/><h1 className="text-3xl font-black mb-5">Orders</h1>
    <div className="glass p-4 flex flex-wrap gap-2 mb-4">
      <input className="input !w-64" placeholder="Search order, customer, UTR…" value={q} onChange={e=>setQ(e.target.value)}/>
      <button className="btn btn-primary" onClick={()=>{setPage(1);load()}}>Search</button>
      <select className="input !w-44" value={status} onChange={e=>{setStatus(e.target.value);setPage(1)}}>
        <option value="">All statuses</option><option>PENDING</option><option>SUCCESS</option><option>EXPIRED</option><option>FAILED</option></select>
      <button className="btn btn-gold" onClick={exportCsv}>Export CSV</button>
    </div>
    <div className="glass p-4 overflow-x-auto"><table className="w-full text-sm min-w-[720px]">
      <thead><tr className="text-left text-indigo-200"><th className="py-2">Order</th><th>Customer</th><th>Amount</th><th>Payable</th><th>Status</th><th>Created</th><th></th></tr></thead>
      <tbody>{rows.map(o=><tr key={o.order_id} className="border-t border-white/10">
        <td className="py-2 font-mono text-xs">{o.order_id.slice(0,18)}…</td><td>{o.customer_name||'—'}<div className="text-indigo-300 text-xs">{o.customer_email}</div></td>
        <td>{inr(o.amount)}</td><td className="font-bold">{inr(o.payable_amount)}</td><td><StatusBadge s={o.status}/></td>
        <td>{new Date(o.created_at).toLocaleString()}</td>
        <td><button className="underline" onClick={()=>api(`/api/orders/${o.order_id}`).then(setDetail).catch((e:any)=>setErr(e.message))}>Details</button></td></tr>)}
      </tbody></table>{rows.length===0&&<p className="text-indigo-200/85 py-4">No orders found.</p>}</div>
    <div className="flex gap-2 mt-4 items-center"><button className="btn btn-ghost" disabled={page<=1} onClick={()=>setPage(page-1)}>← Prev</button>
      <span>Page {page} / {pages}</span><button className="btn btn-ghost" disabled={page>=pages} onClick={()=>setPage(page+1)}>Next →</button></div>
    {detail && <div className="glass p-6 mt-4"><div className="flex justify-between"><h2 className="font-black">Order details</h2>
      <button onClick={()=>setDetail(null)}>✕</button></div>
      <pre className="code mt-3">{JSON.stringify(detail,null,2)}</pre></div>}
  </div>
}

function SettingsPage({user,setUser,nav}:{user:User;setUser:(u:User|null)=>void;nav:(p:string)=>void}){
  const [s,setS]=useState<any>(null); const [err,setErr]=useState(''); const [ok,setOk]=useState('')
  const [gmailPw,setGmailPw]=useState(''); const [secret,setSecret]=useState('')
  const [pw,setPw]=useState({current_password:'',new_password:''})
  useEffect(()=>{ api('/api/settings').then(setS).catch((e:any)=>setErr(e.message)) },[])
  if(!s) return <div className="glass p-8 mt-8"><Err e={err}/>Loading settings…</div>
  const save=async()=>{ setErr('');setOk(''); try{ const d=await api('/api/settings',{method:'PUT',
    body:JSON.stringify({...s,gmail_app_password:gmailPw})}); setS(d); setGmailPw(''); setOk('Settings saved ✅') }catch(e:any){setErr(e.message)} }
  const gmailTest=async()=>{ setErr('');setOk(''); try{ const d=await api('/api/settings/gmail/test',{method:'POST'}); setOk(d.message+' ✅') }catch(e:any){setErr(e.message)} }
  const disconnect=async()=>{ if(!confirm('Disconnect Gmail and delete the stored App Password?'))return
    setS(await api('/api/settings/gmail',{method:'DELETE'})); setOk('Gmail disconnected and credential deleted.') }
  const regen=async()=>{ const d=await api('/api/settings/webhook-secret/regenerate',{method:'POST'}); setSecret(d.webhook_secret) }
  const changePw=async()=>{ try{ await api('/api/auth/change-password',{method:'POST',body:JSON.stringify(pw)}); setOk('Password changed ✅') }catch(e:any){setErr(e.message)} }
  const deleteAccount=async()=>{ if(!confirm('Delete your account, orders, API keys and stored Gmail credential? This cannot be undone.'))return
    await api('/api/auth/account',{method:'DELETE'}); localStorage.removeItem('kpg_token'); setUser(null); nav('/') }
  const f=(k:string)=>(e:any)=>setS({...s,[k]:e.target.type==='checkbox'?e.target.checked:e.target.type==='number'?Number(e.target.value):e.target.value})
  return <div className="mt-6 max-w-3xl"><Err e={err}/><Ok e={ok}/><h1 className="text-3xl font-black mb-5">Wallet Settings</h1>
    <div className="glass p-6 space-y-4">
      <h2 className="font-black text-lg">💳 UPI receiving account</h2>
      <div className="grid md:grid-cols-2 gap-4">
        <div><label className="label">UPI ID</label><input className="input" placeholder="yourname@okhdfcbank" value={s.upi_id} onChange={f('upi_id')}/></div>
        <div><label className="label">Payee name (shown on QR page)</label><input className="input" value={s.payee_name} onChange={f('payee_name')}/></div>
        <div><label className="label">Order expiry (minutes)</label><input className="input" type="number" min="5" max="120" value={s.order_expiry_minutes} onChange={f('order_expiry_minutes')}/></div>
      </div>
      <h2 className="font-black text-lg pt-2">📧 Gmail auto-verification</h2>
      <p className="text-sm text-indigo-100/85">Use the Gmail that receives your UPI/FamPay credit emails. Turn ON IMAP in Gmail settings,
        create a Google <b>App Password</b> (Google Account → Security → App passwords) and paste it here — only on this deployed dashboard, never share it in chat.
        It is stored encrypted and never shown again.</p>
      <div className="grid md:grid-cols-2 gap-4">
        <div><label className="label">Gmail address</label><input className="input" placeholder="you@gmail.com" value={s.gmail_address} onChange={f('gmail_address')}/></div>
        <div><label className="label">Google App Password {s.gmail_connected?'(connected ✅ — leave blank to keep)':''}</label>
          <input className="input" type="password" placeholder="16-character app password" value={gmailPw} onChange={e=>setGmailPw(e.target.value)}/></div>
      </div>
      <label className="flex gap-2 text-sm"><input type="checkbox" checked={s.auto_verify_enabled} onChange={f('auto_verify_enabled')}/>
        Enable automatic payment verification from Gmail</label>
      {s.gmail_last_checked_at&&<p className="text-xs text-indigo-200/80">Last checked: {new Date(s.gmail_last_checked_at).toLocaleString()}{s.gmail_last_error?` · Last error: ${s.gmail_last_error}`:''}</p>}
      <div className="flex gap-2 flex-wrap"><button className="btn btn-ghost" onClick={gmailTest}>Test Gmail Connection</button>
        {s.gmail_connected&&<button className="btn btn-red" onClick={disconnect}>Disconnect Gmail</button>}</div>
      <h2 className="font-black text-lg pt-2">🔔 Webhook</h2>
      <div><label className="label">Webhook URL (payment.success / payment.expired)</label>
        <input className="input" placeholder="https://your-site.com/webhook" value={s.webhook_url} onChange={f('webhook_url')}/></div>
      <button className="btn btn-ghost" onClick={regen}>Generate / Regenerate Webhook Secret</button>
      {secret&&<div className="glass p-3 text-sm break-all">Copy now (shown once): <b className="text-yellow-300">{secret}</b></div>}
      <button className="btn btn-primary w-full" onClick={save}>Save Settings</button>
    </div>
    <div className="glass p-6 mt-4 space-y-4"><h2 className="font-black text-lg">👤 Account — {user.name} (@{user.username})</h2>
      <div className="grid md:grid-cols-2 gap-4">
        <div><label className="label">Current password</label><input className="input" type="password" value={pw.current_password} onChange={e=>setPw({...pw,current_password:e.target.value})}/></div>
        <div><label className="label">New password</label><input className="input" type="password" value={pw.new_password} onChange={e=>setPw({...pw,new_password:e.target.value})}/></div>
      </div>
      <button className="btn btn-ghost" onClick={changePw}>Change Password</button>
      <div className="border-t border-red-400/30 pt-4"><button className="btn btn-red" onClick={deleteAccount}>Delete My Account & Data</button></div>
    </div></div>
}

function ApiKeysPage(){
  const [keys,setKeys]=useState<any[]>([]); const [name,setName]=useState('My Website'); const [created,setCreated]=useState(''); const [err,setErr]=useState('')
  const load=()=>api('/api/api-keys').then(d=>setKeys(d.keys)).catch((e:any)=>setErr(e.message))
  useEffect(()=>{load()},[])
  const create=async()=>{ try{ const d=await api('/api/api-keys',{method:'POST',body:JSON.stringify({name})}); setCreated(d.api_key); load() }catch(e:any){setErr(e.message)} }
  const revoke=async(id:number)=>{ if(!confirm('Revoke this API key?'))return; await api(`/api/api-keys/${id}`,{method:'DELETE'}); load() }
  return <div className="mt-6 max-w-3xl"><Err e={err}/><h1 className="text-3xl font-black mb-5">API Keys</h1>
    <div className="glass p-6"><div className="flex gap-2 flex-wrap">
      <input className="input !w-64" value={name} onChange={e=>setName(e.target.value)} placeholder="Key name"/>
      <button className="btn btn-gold" onClick={create}>Generate API Key</button></div>
      {created&&<div className="glass p-4 mt-4 text-sm break-all">Copy now — shown only once:<br/><b className="text-yellow-300">{created}</b></div>}
      <p className="text-xs text-indigo-200/80 mt-3">Send the key only in the <code>X-Api-Key</code> header. Never put it in a URL.</p>
      <div className="mt-5">{keys.map(k=><div key={k.id} className="flex justify-between items-center py-3 border-t border-white/10 text-sm flex-wrap gap-2">
        <div><b>{k.name}</b> <span className="font-mono text-indigo-200">{k.masked}</span>
          <div className="text-indigo-300 text-xs">Created {new Date(k.created_at).toLocaleString()}
          {k.last_used_at?` · Last used ${new Date(k.last_used_at).toLocaleString()}`:''}</div></div>
        {k.revoked?<span className="badge bg-red-500/25 text-red-300">REVOKED</span>
          :<button className="btn btn-red !py-1.5" onClick={()=>revoke(k.id)}>Revoke</button>}</div>)}
      {keys.length===0&&<p className="text-indigo-200/85 text-sm">No API keys yet.</p>}</div>
    </div></div>
}

function WebhooksPage(){
  const [rows,setRows]=useState<any[]>([]); const [logs,setLogs]=useState<any[]>([]); const [msg,setMsg]=useState(''); const [err,setErr]=useState('')
  const load=()=>{ api('/api/webhooks').then(d=>setRows(d.deliveries)).catch((e:any)=>setErr(e.message))
                  api('/api/audit').then(d=>setLogs(d.logs)).catch(()=>{}) }
  useEffect(load,[])
  const test=async()=>{ setErr(''); try{ const d=await api('/api/webhooks/test',{method:'POST'})
    setMsg(`Test webhook: ${d.status}${d.last_status_code?` (HTTP ${d.last_status_code})`:''}`); load() }catch(e:any){setErr(e.message)} }
  return <div className="mt-6"><Err e={err}/><Ok e={msg}/><h1 className="text-3xl font-black mb-5">Webhooks & Activity</h1>
    <button className="btn btn-gold mb-4" onClick={test}>Send Test Webhook</button>
    <div className="glass p-5 overflow-x-auto"><h2 className="font-black mb-3">Delivery log</h2>
      <table className="w-full text-sm min-w-[640px]"><thead><tr className="text-left text-indigo-200">
        <th className="py-2">Event</th><th>Order</th><th>Status</th><th>Attempts</th><th>HTTP</th><th>Time</th></tr></thead>
        <tbody>{rows.map(d=><tr key={d.id} className="border-t border-white/10"><td className="py-2">{d.event}</td>
          <td className="font-mono text-xs">{String(d.order_id).slice(0,18)}</td><td><StatusBadge s={d.status==='DELIVERED'?'SUCCESS':d.status}/></td>
          <td>{d.attempts}</td><td>{d.last_status_code||'—'}</td><td>{new Date(d.created_at).toLocaleString()}</td></tr>)}</tbody></table>
      {rows.length===0&&<p className="text-indigo-200/85 text-sm">No webhook deliveries yet.</p>}</div>
    <div className="glass p-5 mt-4"><h2 className="font-black mb-3">Security activity</h2>
      {logs.map((l,i)=><div key={i} className="flex justify-between py-1.5 border-b border-white/10 text-sm">
        <span>{l.action}{l.detail?` · ${l.detail}`:''}</span><span className="text-indigo-300">{new Date(l.created_at).toLocaleString()}</span></div>)}
      {logs.length===0&&<p className="text-indigo-200/85 text-sm">No activity yet.</p>}</div>
  </div>
}

function DocsPage(){
  const base=location.origin
  return <div className="mt-6 max-w-4xl"><h1 className="text-3xl font-black mb-2">API Documentation</h1>
    <p className="text-indigo-100/85 mb-6">Authenticate every API call with the <code>X-Api-Key</code> header. Never put your API key in a URL.</p>
    <div className="glass p-6 mb-4"><h2 className="font-black text-lg mb-3">1. Create order — POST /api/create-order</h2>
      <pre className="code">{`curl -X POST ${base}/api/create-order \\
  -H "X-Api-Key: YOUR_API_KEY" \\
  -H "Content-Type: application/json" \\
  -H "Idempotency-Key: my-unique-ref-123" \\
  -d '{
    "amount": 100,
    "customer_name": "Ravi Kumar",
    "customer_email": "ravi@example.com",
    "redirect_url": "https://your-site.com/payment-done",
    "webhook_url": "https://your-site.com/webhook",
    "reference": "ORDER-123"
  }'`}</pre>
      <pre className="code mt-3">{`{
  "success": true,
  "order_id": "ord_...",
  "amount": 100.0,
  "payable_amount": 100.01,
  "status": "PENDING",
  "payment_url": "${base}/pay/ord_...",
  "qr_code_url": "${base}/api/pay/ord_.../qr.png",
  "upi_intent": "upi://pay?pa=...&am=100.01&cu=INR",
  "expires_at": "2026-01-01T10:15:00Z"
}`}</pre>
      <p className="text-sm text-indigo-100/85 mt-3">Redirect your customer to <code>payment_url</code>. The payable amount adds a few unique paise so email verification can match exactly.</p></div>
    <div className="glass p-6 mb-4"><h2 className="font-black text-lg mb-3">2. Check status — GET /api/orders/{"{order_id}"}</h2>
      <pre className="code">{`curl ${base}/api/orders/ord_... -H "X-Api-Key: YOUR_API_KEY"`}</pre>
      <p className="text-sm text-indigo-100/85 mt-3">Status is one of <b>PENDING</b>, <b>SUCCESS</b>, <b>EXPIRED</b>, <b>FAILED</b>. Always confirm SUCCESS on your server before delivering goods.</p></div>
    <div className="glass p-6"><h2 className="font-black text-lg mb-3">3. Webhook</h2>
      <p className="text-sm text-indigo-100/85 mb-3">On success/expire we POST JSON to your webhook URL with headers
        <code> X-KalamPay-Event</code>, <code>X-KalamPay-Timestamp</code> and <code>X-KalamPay-Signature: sha256=&lt;hmac&gt;</code>.
        Retries happen automatically with backoff.</p>
      <pre className="code">{`{
  "event": "payment.success",
  "order_id": "ord_...",
  "status": "SUCCESS",
  "amount": 100.0,
  "payable_amount": 100.01,
  "utr": "123456789012",
  "reference": "ORDER-123",
  "paid_at": "2026-01-01T10:05:00Z"
}`}</pre>
      <pre className="code mt-3">{`// Verify signature (Node.js)
const crypto = require('crypto');
const expected = 'sha256=' + crypto.createHmac('sha256', WEBHOOK_SECRET)
  .update(rawBody).digest('hex');
if (expected !== req.headers['x-kalampay-signature']) reject();`}</pre></div>
  </div>
}

function AdminPage(){
  const [stats,setStats]=useState<any>(null); const [users,setUsers]=useState<any[]>([]); const [orders,setOrders]=useState<any[]>([]); const [err,setErr]=useState('')
  const load=()=>{ api('/api/admin/stats').then(setStats).catch((e:any)=>setErr(e.message))
    api('/api/admin/users').then(d=>setUsers(d.users)).catch(()=>{})
    api('/api/admin/orders').then(d=>setOrders(d.orders)).catch(()=>{}) }
  useEffect(load,[])
  const toggle=async(u:any)=>{ await api(`/api/admin/users/${u.id}/${u.is_disabled?'enable':'disable'}`,{method:'POST'}); load() }
  return <div className="mt-6"><Err e={err}/><h1 className="text-3xl font-black mb-5">Super Admin</h1>
    {stats&&<div className="grid grid-cols-2 md:grid-cols-5 gap-4 mb-4">
      {[['Users',stats.users],['Orders',stats.orders],['Success',stats.success_orders],['Pending',stats.pending_orders],['Success Amount',inr(stats.success_amount)]]
        .map(([t,v])=><div key={t as string} className="glass p-5"><div className="text-sm text-indigo-200">{t}</div>
          <div className="text-2xl font-black">{v}</div></div>)}</div>}
    <div className="glass p-5 mb-4"><h2 className="font-black mb-3">Users</h2>
      {users.map(u=><div key={u.id} className="flex justify-between py-2 border-b border-white/10 text-sm flex-wrap gap-2">
        <span><b>{u.name}</b> @{u.username} · {u.email} {u.is_admin&&<span className="badge bg-yellow-500/25 text-yellow-300">ADMIN</span>}
        {u.is_disabled&&<span className="badge bg-red-500/25 text-red-300">DISABLED</span>}</span>
        <button className={`btn !py-1.5 ${u.is_disabled?'btn-green':'btn-red'}`} onClick={()=>toggle(u)}>{u.is_disabled?'Enable':'Disable'}</button></div>)}</div>
    <div className="glass p-5"><h2 className="font-black mb-3">Recent orders (all users)</h2>
      {orders.map(o=><div key={o.order_id} className="flex justify-between py-2 border-b border-white/10 text-sm">
        <span className="font-mono text-xs">{o.order_id.slice(0,18)}… · user #{o.user_id}</span>
        <span>{inr(o.payable_amount)} <StatusBadge s={o.status}/></span></div>)}
      {orders.length===0&&<p className="text-indigo-200/85 text-sm">No orders yet.</p>}</div>
    <p className="text-xs text-indigo-200/70 mt-4">Admin can never see users' Gmail App Passwords or full API keys.</p></div>
}

function PayPage({id}:{id:string}){
  const [pay,setPay]=useState<any>(null); const [err,setErr]=useState(''); const [now,setNow]=useState(Date.now())
  useEffect(()=>{ const load=()=>fetch(`/api/pay/${id}`).then(async r=>{ const d=await r.json()
      if(!r.ok) throw new Error(d.detail||'Payment not found'); setPay(d) }).catch((e:any)=>setErr(e.message))
    load(); const a=setInterval(load,3000); const b=setInterval(()=>setNow(Date.now()),1000)
    return ()=>{clearInterval(a);clearInterval(b)} },[id])
  useEffect(()=>{ if(pay?.status==='SUCCESS'&&pay.redirect_url){
    const t=setTimeout(()=>{location.href=pay.redirect_url},3000); return ()=>clearTimeout(t)} },[pay?.status])
  if(err) return <div className="max-w-md mx-auto mt-16 glass p-8 text-center"><div className="text-5xl mb-3">⚠️</div><p>{err}</p></div>
  if(!pay) return <div className="max-w-md mx-auto mt-16 glass p-8 text-center">Loading payment…</div>
  const secs=Math.max(0,Math.floor((new Date(pay.expires_at).getTime()-now)/1000))
  const mm=String(Math.floor(secs/60)).padStart(2,'0'), ss=String(secs%60).padStart(2,'0')
  return <div className="max-w-md mx-auto mt-8">
    <div className="text-center mb-4"><div className="text-xl font-black">💎 <span className="grad-text">{APP}</span></div></div>
    <div className="glass p-7 text-center">
      {pay.status==='SUCCESS' ? <><div className="text-6xl mb-3">✅</div><h1 className="text-2xl font-black text-green-300">Payment Successful!</h1>
        <p className="mt-2 text-indigo-100/90">{inr(pay.payable_amount)} paid to {pay.payee_name}</p>
        {pay.redirect_url&&<><p className="text-sm text-indigo-200 mt-3">Redirecting you back in 3 seconds…</p>
          <a className="btn btn-green mt-4" href={pay.redirect_url}>Continue →</a></>}</>
      : pay.status==='EXPIRED'||pay.status==='FAILED' ? <><div className="text-6xl mb-3">⏰</div>
        <h1 className="text-2xl font-black text-red-300">Payment {pay.status==='EXPIRED'?'Expired':'Failed'}</h1>
        <p className="mt-2 text-indigo-100/90">Please go back and create a new payment.</p>
        {pay.redirect_url&&<a className="btn btn-ghost mt-4" href={pay.redirect_url}>Go Back</a>}</>
      : <><p className="text-indigo-200 text-sm">Pay exactly</p>
        <div className="text-4xl font-black my-1">{inr(pay.payable_amount)}</div>
        <p className="text-sm text-indigo-100/90">to <b>{pay.payee_name}</b><br/><span className="font-mono text-indigo-200">{pay.upi_id}</span></p>
        <div className="bg-white rounded-3xl p-4 inline-block mt-5"><img src={pay.qr_code_url} alt="UPI QR code" className="w-60 h-60"/></div>
        <p className="text-xs text-yellow-200 mt-3">⚠️ Pay the exact amount {inr(pay.payable_amount)} — the extra paise identify your payment automatically.</p>
        <a className="btn btn-green w-full mt-4 text-lg" href={pay.upi_intent}>📱 Pay with UPI App</a>
        <div className="mt-4 text-sm">⏳ Expires in <b className="text-yellow-300">{mm}:{ss}</b>
          <span className="block text-indigo-200/80 mt-1 animate-pulse">Waiting for payment… this page updates automatically.</span></div></>}
    </div>
    <p className="text-center text-xs text-indigo-200/70 mt-4">Secure UPI payment • Money goes directly to the merchant's UPI ID</p>
  </div>
}

function TermsPage(){ return <div className="max-w-3xl mx-auto mt-8 glass p-7 space-y-4 text-sm leading-relaxed">
  <h1 className="text-3xl font-black">Terms of Service</h1>
  <p>{APP} is an independent payment-checkout and verification tool. It is not a bank, payment aggregator, or UPI settlement service, and is not affiliated with FamPay, Google, NPCI or any bank.</p>
  <p>Payments are made by customers directly to your own UPI ID. We never receive, hold or settle your money.</p>
  <p>Automatic verification depends on payment-notification emails arriving in the Gmail account you connect. It is not a guarantee of settlement. You must verify important payments in your UPI/bank app before delivering goods or services.</p>
  <p>You are responsible for your account, API keys, Gmail App Password, taxes, refunds, and for complying with applicable laws. If you are under 18, you may use this service only with parent/legal-guardian guidance, supervision and affirmative consent.</p>
  <p>We may disable accounts used for fraud, abuse, or illegal activity. The service is provided "as is" without warranties.</p></div> }

function PrivacyPage(){ return <div className="max-w-3xl mx-auto mt-8 glass p-7 space-y-4 text-sm leading-relaxed">
  <h1 className="text-3xl font-black">Privacy Policy</h1>
  <p>We store your account details, UPI ID, orders, API key hashes, webhook settings and audit logs to operate the gateway.</p>
  <p>Your Gmail App Password is stored encrypted, is never displayed, and is used only to read recent payment-notification emails for verification. You can disconnect Gmail or delete your account at any time to remove it.</p>
  <p>We do not sell your data. Payment customers' names/emails provided via the API are stored with their orders so you can manage them.</p>
  <p>Admins cannot view your Gmail App Password or full API keys.</p></div> }
