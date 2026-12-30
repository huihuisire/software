const el=id=>document.getElementById(id)
let token="",current=null,items=[],role="",config
function text(tag,value){const out=document.createElement(tag);out.textContent=value;return out}
async function call(method="GET",body){
 const response=await fetch("/records",{method,headers:{Authorization:"Bearer "+token,"Content-Type":"application/json"},body:body?JSON.stringify(body):undefined})
 if(!response.ok)throw Error(response.status===401?"请检查访问口令。":"操作未完成，请核对填写内容与权限。")
 return response.json()
}
async function run(fn){
 if(el("login").ariaBusy==="true")return
 el("login").ariaBusy="true"
 try{await fn()}catch(e){el("message").textContent=e.message}
 finally{el("login").ariaBusy="false"}
}
function draw(){
 const list=items.filter(r=>(r.title+" "+r.note).includes(el("search").value.trim()))
 el("rows").replaceChildren()
 if(!list.length)el("rows").append(text("p","暂无匹配记录"))
 for(const row of list){
  const entry=document.createElement("article")
  entry.append(text("b",row.title),text("span",row.note),text("strong",row.status))
  if(role==="管理员"){
   const action=text("button","编辑")
   action.onclick=()=>{current=row.id;for(const key of ["title","note","status"])el("edit").elements[key].value=row[key];el("edit").elements.title.focus()}
   entry.append(action)
  }
  el("rows").append(entry)
 }
 el("metrics").replaceChildren(...config.states.map(s=>text("div",s+"　"+items.filter(i=>i.status===s).length)))
}
async function refresh(){
 const response=await call()
 items=response.items;role=response.role
 el("login").hidden=true;el("logout").hidden=false;el("app").hidden=false;el("edit").hidden=role!=="管理员"
 el("message").textContent="当前身份　"+role
 draw()
}
el("login").onsubmit=e=>{e.preventDefault();token=e.target.elements.password.value;run(refresh)}
el("logout").onclick=()=>location.reload()
el("search").oninput=draw
el("edit").onsubmit=e=>{
 e.preventDefault()
 const form=e.currentTarget
 run(async()=>{
  const values=Object.fromEntries(new FormData(form))
  if(current)values.id=current
  await call("POST",values);current=null;form.reset();await refresh()
  el("message").textContent="已保存"
 })
}
run(async()=>{
 config=await (await fetch("/config")).json()
 document.body.dataset.theme=config.style
 document.title=document.querySelector("h1").textContent=config.title
 el("domain").textContent=config.domain+"　/　"+config.direction
 el("nameLabel").textContent=config.labels[0];el("noteLabel").textContent=config.labels[1]
 if(config.domain==="库存管理"){const n=el("edit").elements.note;n.type="number";n.min=0;n.max=99999999}
 el("filter").hidden=!config.modules.includes("关键词搜索")
 el("metrics").hidden=!config.modules.includes("状态统计")
 for(const state of config.states)el("edit").elements.status.add(new Option(state,state))
})
