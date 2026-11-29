const $ = id => document.getElementById(id);
const sessions = [];
let file, current, activeGroup, busy = false;
function route() {
  let page = location.hash.slice(1);
  if (!['home','upload','result','history'].includes(page)) page='home';
  if (page==='result' && !current) page='upload';
  for (const section of document.querySelectorAll('main > section')) section.hidden=section.id!==page;
  for (const a of document.querySelectorAll('nav a')) {
    if (a.hash==='#'+(page==='result'?'upload':page)) a.setAttribute('aria-current','page');
    else a.removeAttribute('aria-current');
  }
  closeIssue();
  scrollTo(0,0);
}
window.onhashchange=route;
$('profile').onclick=()=>$('account').showModal();
function node(tag,text,cls) {
  const n=document.createElement(tag);
  n.textContent=text;
  if(cls)n.className=cls;
  return n;
}
function choose(f) {
  if(busy || !f)return;
  file=null;
  if (!/\.(docx|pdf|txt)$/i.test(f.name) || f.size>8000000 || !f.size)
    $('status').textContent='Выберите DOCX, PDF или TXT размером до 8 МБ с содержимым.';
  else {
    file=f;
    $('filetype').textContent=f.name.split('.').pop().toUpperCase();
    $('status').textContent=f.name+' · '+Math.ceil(f.size/1024)+' КБ · готов к проверке';
  }
  $('start').disabled=!file;
}
$('file').onchange=e=>{choose(e.target.files[0]);e.target.value=''};
$('drop').ondragover=e=>{e.preventDefault();$('drop').classList.add('over')};
$('drop').ondragleave=()=>$('drop').classList.remove('over');
$('drop').ondrop=e=>{e.preventDefault();$('drop').classList.remove('over');choose(e.dataTransfer.files[0])};
async function run(demo=false) {
  if(busy || (!demo&&!file))return;
  busy=true;
  for(const id of ['start','demo','file'])$(id).disabled=true;
  $('status').textContent='Проверяем документ…';
  try {
    const name=demo?'demo.docx':file.name;
    const body=demo?await (await fetch('/demo.docx')).blob():file;
    const res=await fetch('/check',{method:'POST',headers:{'X-Filename':encodeURIComponent(name)},body});
    if(!res.ok)throw Error(await res.text());
    const data=await res.json();
    const entry={...data,name,body,choices:new Map(data.result.issues.filter(canCorrect).map(i=>[i.id,i.suggestions[0]])),time:new Date().toLocaleTimeString('ru',{hour:'2-digit',minute:'2-digit'})};
    sessions.unshift(entry);
    $('total').textContent=sessions.length;
    $('last').replaceChildren(historyButton(entry));
    $('records').replaceChildren(...sessions.map(historyButton));
    showResult(entry);
    file=null;
    $('status').textContent='Документ не выбран';
  } catch(e){$('status').textContent='Ошибка чтения. '+e.message}
  finally {busy=false;$('demo').disabled=$('file').disabled=false;$('start').disabled=!file}
}
$('demo').onclick=()=>run(true);
$('start').onclick=()=>run();
function historyButton(entry){
  const b=node('button',entry.name+' · '+entry.time,'card');
  b.onclick=()=>showResult(entry);
  return b;
}
function canCorrect(issue){
  return issue.confidence==='Ошибка' && issue.suggestions.length>0;
}
function showResult(entry){
  closeIssue();
  current=entry;
  const r=entry.result;
  const errors=r.issues.filter(i=>i.confidence==='Ошибка').length;
  const manual=r.issues.length-errors;
  $('filename').textContent=entry.name;
  $('ring').title='Обработка завершена';
  $('summary').textContent='Проверка завершена · ошибок: '+errors;
  $('error-count').textContent=errors;
  $('warnings').textContent=r.warnings.join(' ');
  $('manual-note').hidden=!manual;
  $('manual-note').textContent='Требуется ручная проверка: '+manual+'.';
  $('correction-status').textContent='';
  updateCorrectionButton();
  draw();
  location.hash='result';
}
function tone(category){
  return ({
    'Орфография':'spelling', 'Грамматика':'grammar',
    'Пунктуация и оформление':'grammar', 'ФИО':'person',
    'Организация':'organization', 'Топоним':'place',
    'Должность':'role', 'Стиль':'style'
  })[category]||'style';
}
function overlaps(changes){
  let previousEnd=-1, previousStart=-1;
  for(const issue of [...changes].sort((a,b)=>a.start-b.start)){
    if(issue.start<previousEnd||issue.start===previousStart)return true;
    previousEnd=issue.end;
    previousStart=issue.start;
  }
  return false;
}
function selectedConflicts(){
  return current.result.blocks.some(block=>overlaps(current.result.issues.filter(
    issue=>issue.block_id===block.id&&current.choices.has(issue.id))));
}
function groupsFor(block){
  const groups=[];
  const issues=current.result.issues.filter(i=>i.block_id===block.id)
    .sort((a,b)=>a.start-b.start||a.end-b.end);
  for(const issue of issues){
    const last=groups[groups.length-1];
    if(last&&(issue.start<last.end||issue.start===last.start)){
      last.end=Math.max(last.end,issue.end);
      last.issues.push(issue);
    }else{
      groups.push({start:issue.start,end:issue.end,issues:[issue],
        key:'fragment-'+block.id+'-'+groups.length});
    }
  }
  return groups;
}
function draw(){
  const paper=$('document-paper');
  paper.replaceChildren();
  for(const block of current.result.blocks){
    const paragraph=node('p','','document-block');
    paragraph.dataset.blockId=block.id;
    if(block.label!=='Абзац')paper.append(node('small',block.label,'block-kind'));
    // Все границы относятся к исходному блоку. Unicode-разбиение сохраняет
    // координаты после эмодзи. Группы позволяют выбрать пересекающиеся замечания.
    const chars=Array.from(block.text);
    let cursor=0;
    for(const group of groupsFor(block)){
      paragraph.append(document.createTextNode(chars.slice(cursor,group.start).join('')));
      const chosen=group.issues.filter(i=>current.choices.has(i.id));
      let text=chars.slice(group.start,group.end);
      if(!overlaps(chosen)){
        for(const issue of [...chosen].sort((a,b)=>b.start-a.start)){
          text.splice(issue.start-group.start,issue.end-issue.start,
            ...Array.from(current.choices.get(issue.id)));
        }
      }
      const first=group.issues[0];
      const mark=node('button',text.join('')||'▏','error-mark tone-'+tone(first.category));
      mark.type='button';
      mark.id=group.key;
      mark.dataset.blockId=block.id;
      mark.dataset.start=group.start;
      mark.dataset.end=group.end;
      mark.classList.toggle('is-applied',chosen.length>0&&!overlaps(chosen));
      mark.setAttribute('aria-label',group.issues.map(i=>i.category+': '+(i.original||'место вставки')).join('. '));
      mark.setAttribute('aria-haspopup','dialog');
      mark.setAttribute('aria-expanded',String(activeGroup?.key===group.key));
      mark.onclick=()=>{
        closeIssue();
        activeGroup=group;
        openIssue();
        ($('issue-popover').querySelector('input')||$('issue-popover').querySelector('button')).focus();
      };
      paragraph.append(mark);
      cursor=group.end;
    }
    paragraph.append(document.createTextNode(chars.slice(cursor).join('')));
    paper.append(paragraph);
  }
  if(activeGroup)openIssue();
}
function closeIssue(){
  if(activeGroup)document.getElementById(activeGroup.key)?.setAttribute('aria-expanded','false');
  activeGroup=null;
  $('issue-popover').hidden=true;
}
function positionIssue(){
  const anchor=activeGroup&&document.getElementById(activeGroup.key);
  if(!anchor)return closeIssue();
  const popup=$('issue-popover');
  const rect=anchor.getBoundingClientRect();
  const left=Math.max(12,Math.min(rect.left,innerWidth-popup.offsetWidth-12));
  let top=rect.bottom+8;
  if(top+popup.offsetHeight>innerHeight-12)top=rect.top-popup.offsetHeight-8;
  popup.style.left=left+'px';
  popup.style.top=Math.max(12,top)+'px';
}
function displayReason(reason){
  const text=reason
    .replace(/,\s*возможно\s*,\s*/giu,' ')
    .replace(/(^|[\s,:;—–-])возможно(?=[\s,.;:!?]|$)[,\s]*/giu,'$1')
    .trim();
  return text.replace(/^[а-яё]/u,letter=>letter.toUpperCase());
}
function openIssue(){
  const popup=$('issue-popover');
  popup.replaceChildren();
  const close=node('button','Закрыть','close-popover');
  close.onclick=()=>{
    const key=activeGroup?.key;
    closeIssue();
    document.getElementById(key)?.focus();
  };
  popup.append(close);
  for(const issue of activeGroup.issues){
    const section=node('div','','issue-detail tone-'+tone(issue.category));
    section.append(node('h3',issue.category),node('p',issue.confidence),
      node('p',displayReason(issue.reason)));
    if(canCorrect(issue)){
      const label=node('label','','replacement');
      const checkbox=document.createElement('input');
      checkbox.type='checkbox';
      checkbox.id='choice-'+issue.id;
      checkbox.checked=current.choices.has(issue.id);
      const options=document.createElement('select');
      options.id='replacement-'+issue.id;
      options.setAttribute('aria-label','Замена для '+(issue.original||'места вставки'));
      options.replaceChildren(...issue.suggestions.map(s=>new Option(s||'Удалить фрагмент',s)));
      options.value=current.choices.get(issue.id)??issue.suggestions[0];
      const change=event=>{
        if(checkbox.checked)current.choices.set(issue.id,options.value);
        else current.choices.delete(issue.id);
        updateCorrectionButton();
        draw();
        document.getElementById(event.target.id)?.focus();
      };
      checkbox.onchange=change;
      options.onchange=event=>{checkbox.checked=true;change(event)};
      label.append(checkbox,'Применить замену ',options);
      section.append(label);
    }else{
      section.append(node('p','Сверьте этот фрагмент вручную.'));
    }
    popup.append(section);
  }
  popup.hidden=false;
  document.getElementById(activeGroup.key)?.setAttribute('aria-expanded','true');
  positionIssue();
}
document.addEventListener('click',event=>{
  if(!event.target.closest('.error-mark, #issue-popover'))closeIssue();
});
document.addEventListener('keydown',event=>{
  if(event.key==='Escape'&&activeGroup){
    const key=activeGroup.key;
    closeIssue();
    document.getElementById(key)?.focus();
  }
});
$('paper-scroll').addEventListener('scroll',closeIssue);
window.addEventListener('resize',closeIssue);
window.addEventListener('scroll',closeIssue);
function downloadMode(){
  const available=current.result.issues.filter(canCorrect).length;
  return available>0&&current.choices.size===available?'corrected':'annotated';
}
function updateCorrectionButton(){
  const available=current.result.issues.filter(canCorrect).length;
  const all=available>0&&current.choices.size===available;
  const conflict=selectedConflicts();
  const marked=downloadMode()==='annotated';
  const docx=current.name.toLowerCase().endsWith('.docx');
  $('corrected').disabled=Boolean(current.saving)||(marked?!current.result.issues.length:conflict);
  $('download-title').textContent=marked?'Файл с выделенными ошибками':'Исправленная копия';
  $('corrected').textContent=marked?'Скачать файл с выделенными ошибками'
    :docx?'Скачать исправленную копию':'Скачать исправленный текст (TXT)';
  $('correction-note').textContent=marked
    ?docx?'Исходный текст с цветными выделениями. Исправления в файл не вносятся.'
      :'Будет создан HTML с исходным текстом и цветными выделениями.'
    :docx?'Будет создан отдельный DOCX-файл без примечаний.'
      :'Будет создан исправленный TXT-файл.';
  $('chosen-count').textContent=current.choices.size+' из '+available;
  $('preview-count').textContent='Применено: '+current.choices.size;
  $('select-all').disabled=!available;
  $('select-all').textContent=all?'Убрать все изменения':'Выбрать все изменения';
  $('selection-note').textContent=!available?'Доступных исправлений нет.'
    :all?'Все доступные исправления выбраны.'
    :current.choices.size?'В предпросмотре применены выбранные исправления.'
    :'Показан исходный текст. Можно скачать файл с выделенными ошибками.';
  $('preview-conflicts').hidden=!conflict;
  $('preview-conflicts').textContent='Выбранные исправления пересекаются. Нажмите на выделенный фрагмент и оставьте один вариант. До этого он показан в исходном виде.';
}
$('select-all').onclick=()=>{
  const available=current.result.issues.filter(canCorrect);
  if(available.length>0&&current.choices.size===available.length){
    current.choices.clear();
  }else{
    for(const issue of available){
      if(!current.choices.has(issue.id))current.choices.set(issue.id,issue.suggestions[0]);
    }
  }
  closeIssue();
  updateCorrectionButton();
  draw();
};
$('corrected').onclick=async()=>{
  const entry=current;
  if(entry.saving)return;
  const mode=downloadMode();
  const choices=Array.from(entry.choices,([id,replacement])=>({id,replacement}));
  entry.saving=true;
  $('corrected').disabled=true;
  $('correction-status').textContent=mode==='annotated'?'Создаём файл с выделенными ошибками…':'Создаём исправленную копию…';
  try{
    let response;
    if(mode==='annotated'){
      response=await fetch('/annotate',{method:'POST',headers:{'X-Filename':encodeURIComponent(entry.name)},body:entry.body});
    }else{
      const encoded=await new Promise((resolve,reject)=>{
        const reader=new FileReader();
        reader.onload=()=>resolve(reader.result.split(',')[1]);
        reader.onerror=()=>reject(Error('Не удалось прочитать исходный файл.'));
        reader.readAsDataURL(entry.body);
      });
      response=await fetch('/correct',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({
        filename:entry.name,file:encoded,choices
      })});
    }
    if(!response.ok)throw Error(await response.text());
    const extension=entry.name.toLowerCase().endsWith('.docx')?'docx':mode==='annotated'?'html':'txt';
    const link=document.createElement('a');
    link.download=entry.name.replace(/\.[^.]+$/,'')+(mode==='annotated'?'_ошибки.':'_исправлено.')+extension;
    link.href=URL.createObjectURL(await response.blob());
    link.click();
    setTimeout(()=>URL.revokeObjectURL(link.href),1000);
    if(current===entry)$('correction-status').textContent=mode==='annotated'?'Скачан исходный текст с выделенными ошибками.':'Исправленная копия скачана.';
  }catch(error){
    if(current===entry)$('correction-status').textContent=error.message;
  }finally{
    entry.saving=false;
    updateCorrectionButton();
  }
};
$('records').textContent='Проверок пока нет.';
route();
