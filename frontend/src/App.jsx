import { useEffect, useMemo, useRef, useState } from 'react'
import axios from 'axios'
import { MapContainer, TileLayer, GeoJSON, CircleMarker, ZoomControl, useMap } from 'react-leaflet'
import 'leaflet/dist/leaflet.css'
import {
  BarChart3, Bot, ChevronRight, LayoutDashboard, Map as MapIcon, MessageSquarePlus,
  PanelRightClose, RotateCcw, Search, Send, Settings, SlidersHorizontal,
  Sparkles, Table2, X,
} from 'lucide-react'
import './App.css'

const API = '/api'
const CATEGORY_COLORS = {
  Safe:'#67b991', 'Semi-Critical':'#e6c85c', Critical:'#ed9a56',
  'Over-Exploited':'#df665f', Saline:'#a7b1bc', 'Not Assessed':'#cbd3d9',
}
const STATES = ['Andhra Pradesh','Arunachal Pradesh','Assam','Bihar','Chhattisgarh','Delhi','Goa','Gujarat','Haryana','Himachal Pradesh','Jharkhand','Karnataka','Kerala','Madhya Pradesh','Maharashtra','Manipur','Meghalaya','Mizoram','Nagaland','Odisha','Punjab','Rajasthan','Sikkim','Tamil Nadu','Telangana','Tripura','Uttar Pradesh','Uttarakhand','West Bengal']
const CENTERS = {
  Karnataka:[15.3173,75.7139],'Tamil Nadu':[11.1271,78.6569],Kerala:[10.8505,76.2711],
  Maharashtra:[19.7515,75.7139],Punjab:[31.1471,75.3412],Rajasthan:[27.0238,74.2179],
  'Andhra Pradesh':[15.9129,79.74],Telangana:[18.1124,79.0193],Delhi:[28.7041,77.1025],
  'Uttar Pradesh':[26.8467,80.9462],Gujarat:[22.2587,71.1924],Odisha:[20.9517,85.0985],
  'West Bengal':[22.9868,87.8550],
}

function MapController({stateName}) {
  const map = useMap()
  useEffect(() => {
    const container = map.getContainer()
    const observer = new ResizeObserver(() => map.invalidateSize())
    observer.observe(container)
    return () => observer.disconnect()
  }, [map])
  useEffect(() => {
    const center = stateName ? CENTERS[stateName] : null
    if (center) map.flyTo(center, 6, {duration:1.2})
  }, [stateName, map])
  return null
}

function Sidebar({active,setActive}) {
  return (
    <aside className="sidebar">
      <button className="brand-mark" onClick={()=>setActive('assistant')} title="INGRES">IN</button>
      <button className="side-icon" title="New conversation"><MessageSquarePlus size={20}/></button>
      <nav>
        <button title="AI Assistant" className={`side-icon ${active==='assistant'?'active':''}`} onClick={()=>setActive('assistant')}><Bot size={21}/></button>
        <button title="Dashboard" className={`side-icon ${active==='dashboard'?'active':''}`} onClick={()=>setActive('dashboard')}><LayoutDashboard size={21}/></button>
        <button title="Groundwater Analytics" className={`side-icon ${active==='analytics'?'active':''}`} onClick={()=>setActive('analytics')}><BarChart3 size={21}/></button>
      </nav>
      <div className="sidebar-bottom">
        <button className="side-icon" title="Settings"><Settings size={20}/></button>
        <button className="avatar" title="User profile">SR</button>
      </div>
    </aside>
  )
}

function fmt(value) {
  return value == null ? 'Not reported' : Number(value).toLocaleString(undefined,{maximumFractionDigits:2})
}

function IndiaMap({context,setContext,records,selectedRecord,setSelectedRecord,categoryFilter,setCategoryFilter}) {
  const mapRef = useRef(null)
  const [geo,setGeo] = useState(null)
  const [search,setSearch] = useState('')
  const [detailOpen,setDetailOpen] = useState(true)
  useEffect(() => {
    fetch('https://raw.githubusercontent.com/geohacker/india/master/state/india_telengana.geojson')
      .then(r=>r.ok?r.json():null).then(setGeo).catch(()=>setGeo(null))
  },[])
  const visible = useMemo(() => records.filter(r=>categoryFilter==='All'||r.category===categoryFilter),[records,categoryFilter])
  const reset = () => {
    mapRef.current?.setView([22.7,79],5)
    setContext(c=>({...c,state:null,administrative_level:'india'}))
  }
  const runSearch = () => {
    const match=STATES.find(s=>s.toLowerCase().includes(search.trim().toLowerCase()))
    if(match)setContext(c=>({...c,state:match,administrative_level:'state'}))
  }
  const styleState = feature => {
    const p=feature.properties||{}
    const name=p.NAME_1||p.NAME||p.name||p.ST_NM||''
    const active=context.state&&name.toLowerCase().includes(context.state.toLowerCase())
    return {color:active?'#4b82b7':'#a9bbc9',weight:active?1.6:.7,fillColor:active?'#bcd5e8':'#edf4f7',fillOpacity:active?.45:.72}
  }
  return (
    <main className="map-panel">
      <div className="map-toolbar">
        <div><div className="map-title">India Groundwater Map</div><div className="map-subtitle">{context.state||'National view'} · 2020 assessment</div></div>
        <div className="map-actions">
          <button title="Reset to India" onClick={reset}><RotateCcw size={17}/></button>
          <button title="Toggle category filter" onClick={()=>setCategoryFilter(categoryFilter==='All'?'Over-Exploited':'All')}><SlidersHorizontal size={17}/></button>
          <button title="Toggle details" onClick={()=>setDetailOpen(v=>!v)}><PanelRightClose size={17}/></button>
        </div>
      </div>
      <div className="map-body">
        <MapContainer ref={mapRef} center={[22.7,79]} zoom={5} minZoom={4} maxZoom={12} zoomControl={false} attributionControl={false} style={{height:'100%',width:'100%'}}>
          <TileLayer url="https://{s}.basemaps.cartocdn.com/light_nolabels/{z}/{x}/{y}{r}.png"/>
          {geo&&<GeoJSON data={geo} style={styleState}/>}
          {visible.map(r=>r.lat!=null&&r.lon!=null&&(
            <CircleMarker key={r.block_id||`${r.block}-${r.lat}`} center={[r.lat,r.lon]} radius={r.category==='Over-Exploited'?5:4}
              pathOptions={{color:'#fff',weight:1,fillColor:CATEGORY_COLORS[r.category]||'#cbd3d9',fillOpacity:.9}}
              eventHandlers={{click:()=>{setSelectedRecord(r);setDetailOpen(true)}}}/>
          ))}
          <ZoomControl position="bottomright"/>
          <MapController stateName={context.state}/>
        </MapContainer>
        <div className="search-map"><Search size={16}/><input value={search} onChange={e=>setSearch(e.target.value)} onKeyDown={e=>e.key==='Enter'&&runSearch()} placeholder="Search state or district"/>{search&&<button onClick={()=>setSearch('')}><X size={14}/></button>}</div>
        <div className="map-legend">
          {Object.entries(CATEGORY_COLORS).map(([name,color])=>(
            <button key={name} className={categoryFilter===name?'selected':''} onClick={()=>setCategoryFilter(categoryFilter===name?'All':name)}><i style={{background:color}}/> {name}</button>
          ))}
        </div>
        {detailOpen&&(selectedRecord||context.state)&&(
          <div className="location-card">
            {selectedRecord?<>
              <div className="location-head"><div><span className="eyebrow">{selectedRecord.district||'District'}</span><h3>{selectedRecord.block||selectedRecord.state_name}</h3></div><button onClick={()=>setDetailOpen(false)}><X size={16}/></button></div>
              <div className="status-pill" style={{color:CATEGORY_COLORS[selectedRecord.category]||'#768797',background:(CATEGORY_COLORS[selectedRecord.category]||'#768797')+'18'}}>{selectedRecord.category||'Not Assessed'}</div>
              <div className="metrics-grid">
                <div className="metric"><span>Net availability</span><strong>{fmt(selectedRecord.net_annual_availability)}</strong><small>ham</small></div>
                <div className="metric"><span>Total extraction</span><strong>{fmt(selectedRecord.draft_total)}</strong><small>ham</small></div>
                <div className="metric"><span>Development stage</span><strong>{fmt(selectedRecord.stage_pct)}</strong><small>%</small></div>
                <div className="metric"><span>Assessment year</span><strong>{selectedRecord.year||2020}</strong></div>
              </div>
            </>:<><span className="eyebrow">Selected location</span><h3>{context.state}</h3><p>Assessment units available at block level.</p></>}
          </div>
        )}
      </div>
    </main>
  )
}

function ChatMessage({message}) {
  const user=message.role==='user'
  return (
    <div className={`message-row ${user?'user':''}`}>
      {!user&&<div className="bot-avatar"><Bot size={16}/></div>}
      <div className="message-content">
        <div className="message-bubble">{message.text}</div>
        {message.table?.length>0&&<div className="result-table"><div className="table-head"><Table2 size={14}/> Groundwater results</div><div className="table-scroll"><table><thead><tr>{Object.keys(message.table[0]).filter(k=>!['block_id','lat','lon'].includes(k)).slice(0,6).map(k=><th key={k}>{k.replaceAll('_',' ')}</th>)}</tr></thead><tbody>{message.table.slice(0,8).map((r,i)=><tr key={i}>{Object.keys(r).filter(k=>!['block_id','lat','lon'].includes(k)).slice(0,6).map(k=><td key={k}>{r[k]??'—'}</td>)}</tr>)}</tbody></table></div></div>}
      </div>
    </div>
  )
}

function ChatPanel({messages,setMessages,context,setContext,setRecords}) {
  const [input,setInput]=useState('')
  const [loading,setLoading]=useState(false)
  const endRef=useRef(null)
  useEffect(()=>endRef.current?.scrollIntoView({behavior:'smooth'}),[messages,loading])
  const suggested=['What is the groundwater status in Karnataka?','Which states have the highest groundwater extraction?','Show over-exploited blocks in India','Compare groundwater availability in Karnataka and Tamil Nadu']
  const submit=async(text)=>{
    const question=(text||input).trim()
    if(!question||loading)return
    setInput('');setMessages(m=>[...m,{role:'user',text:question}]);setLoading(true)
    try {
      const {data}=await axios.post(`${API}/chat`,{question,context})
      setMessages(m=>[...m,{role:'assistant',text:data.answer,table:data.table}])
      if(data.location)setContext(c=>({...c,...data.location}))
      if(data.location?.state){const r=await axios.get(`${API}/blocks`,{params:{state:data.location.state,limit:500}});setRecords(r.data)}
    } catch {
      const lower=question.toLowerCase()
      const state=STATES.find(s=>lower.includes(s.toLowerCase()))
      if(state)setContext(c=>({...c,state,administrative_level:'state'}))
      setMessages(m=>[...m,{role:'assistant',text:'The live backend is unavailable. Demo mode is active; no unsupported groundwater values are being shown.\n\nStart the API after generating ingres.db to run a real assessment query.'}])
    } finally {setLoading(false)}
  }
  return (
    <section className="chat-panel">
      <header className="chat-header"><div><h1>INGRES AI Assistant</h1><p>Your intelligent groundwater information assistant.</p></div><button className="new-conversation" onClick={()=>setMessages([])}><MessageSquarePlus size={16}/> New conversation</button></header>
      <div className="conversation">
        {messages.length===0?<div className="welcome"><div className="welcome-icon"><Sparkles size={22}/></div><h2>Explore India's groundwater resources through natural conversations.</h2><p>Ask questions about groundwater availability, extraction, development stages and geographical assessment across India.</p><div className="suggestions">{suggested.map(q=><button key={q} onClick={()=>submit(q)}><span>{q}</span><ChevronRight size={16}/></button>)}</div></div>:<div className="message-list">{messages.map((m,i)=><ChatMessage key={i} message={m}/>)}{loading&&<div className="message-row"><div className="bot-avatar"><Bot size={16}/></div><div className="typing"><i/><i/><i/></div></div>}<div ref={endRef}/></div>}
      </div>
      <div className="chat-composer"><div className="input-wrap"><textarea rows="1" value={input} onChange={e=>setInput(e.target.value)} onKeyDown={e=>{if(e.key==='Enter'&&!e.shiftKey){e.preventDefault();submit()}}} placeholder="Ask about groundwater in India..."/><button className="send" onClick={()=>submit()} disabled={!input.trim()||loading}><Send size={18}/></button></div><div className="input-note">INGRES can make mistakes. Verify against the assessment source.</div></div>
    </section>
  )
}

export default function App() {
  const [active,setActive]=useState('assistant')
  const [mobileView,setMobileView]=useState('chat')
  const [messages,setMessages]=useState([])
  const [records,setRecords]=useState([])
  const [selectedRecord,setSelectedRecord]=useState(null)
  const [categoryFilter,setCategoryFilter]=useState('All')
  const [context,setContext]=useState({state:null,district:null,block:null,administrative_level:'india',category_filter:'All',assessment_year:2020})
  useEffect(()=>{axios.get(`${API}/blocks?limit=1000`).then(r=>setRecords(r.data)).catch(()=>setRecords([]))},[])
  return (
    <div className="app-shell">
      <Sidebar active={active} setActive={setActive}/>
      {active==='assistant'?<>
        <div className="mobile-switch">
          <button className={mobileView==='chat'?'selected':''} onClick={()=>setMobileView('chat')}><Bot size={15}/> Chat</button>
          <button className={mobileView==='map'?'selected':''} onClick={()=>setMobileView('map')}><MapIcon size={15}/> Map</button>
        </div>
        <div className={`chat-view ${mobileView==='chat'?'mobile-active':''}`}>
          <ChatPanel messages={messages} setMessages={setMessages} context={context} setContext={setContext} setRecords={setRecords}/>
        </div>
        <div className={`map-view ${mobileView==='map'?'mobile-active':''}`}>
          <IndiaMap context={context} setContext={setContext} records={records} selectedRecord={selectedRecord} setSelectedRecord={setSelectedRecord} categoryFilter={categoryFilter} setCategoryFilter={setCategoryFilter}/>
        </div>
      </>:<main className="placeholder-page"><div className="placeholder-icon">{active==='dashboard'?<LayoutDashboard/>:<BarChart3/>}</div><h1>{active==='dashboard'?'Groundwater dashboard':'Groundwater analytics'}</h1><p>Connect these views to the real /api/stats and /api/states endpoints.</p></main>}
    </div>
  )
}
