'use strict';
// Organise the agency records themselves into reusable sections. UI and exports use the same fields.
const facts = (() => {
 const missing='Not indexed', dash='—';
 const join=(...parts)=>parts.filter(v=>!cmissing(v)).join(' · ');
 const unique=xs=>[...new Set(xs.filter(x=>!cmissing(x)))];
 const numeric=(v,places=6)=>valid(v)?decimal(v,places):dash;
 const euros=v=>valid(v)?euro(v,v%1===0?0:2,6):dash;
 const price=v=>valid(v)?euro(v,2,6):dash;
 const diff=(x,y)=>Number((x-y).toFixed(8));
 const pct=v=>valid(v)?numeric(Math.abs(v)<=1?v*100:v)+'%':dash;
 const slot=(label,value,unit='',meta={})=>({label,value,unit,...meta});
 const line=(title,items,src={},note='',em=false)=>({title,items,src,note,em});
 const group=(name,lines,options={})=>({name,lines,...options});
 const pick=(key,label,values,index=0)=>({key,label,values,index});
 const cite=(source,page=source?.page,table=source?.table)=>({page,table,url:source?.url,check:source?.check});
 const asPage=s=>s?.page?'p. '+s.page+(s.table?' · '+s.table:''):s?.table||'Source';
 const context=(title,body)=>({title,body});
 const amount=(l,n,meta)=>slot(l,n,'€',meta);
 const range=(a,b,unit='€')=>[slot('Low',a,unit),slot('High',b,unit)];
 const tabName=t=>String(t||'').replace(/^T(\d+)$/,'Table $1');
 function format(i){
  const v=i.value;
  if(cmissing(v))return i.status||dash;
  if(!valid(v))return String(v);
  const sign=i.signed?(v>0?'+':v<0?'−':''):'';
  const x=i.signed?Math.abs(v):v;
  if(i.unit==='%')return numeric(x)+'%';
  if(i.unit.startsWith('€'))return sign+(i.precise?price(x):euros(x));
  return sign+numeric(x);
 }
 function sourceHref(s){
  if(!s?.url)return '';
  return s.page?withPage(s.url,s.page):s.url;
 }
 function srcLink(s,force=false){
  const u=sourceHref(s);
  if(!force&&!s?.page&&!s?.table)return '';
  return link(u,asPage(s),'f-page','')||(s?.page?'<span class="f-plain">'+esc(asPage(s))+'</span>':'');
 }
 function val(i){
  const raw=format(i);
  const na=cmissing(i.value);
  return '<span class="f-number'+(na?' f-na':'')+'">'+esc(raw)+'</span>';
 }
 function rowHtml(row){
  const multi=row.items.length>1,ref=srcLink(row.src),after=srcLink(row.second);
  const head=row.title||ref||after?'<div class="f-rowname"><span>'+esc(row.title)+'</span>'+(ref||after?'<span class="f-links">'+ref+(after!==ref?after:'')+'</span>':'')+'</div>':'';
  return '<div class="f-row'+(row.em?' f-important':'')+(!multi?' f-single':'')+'">'+head+
    (row.items.length?'<div class="f-values" style="--n:'+row.items.length+'">'+row.items.map(i=>'<div>'+(i.label?'<span class="f-label">'+esc(i.label)+'</span>':'')+val(i)+'</div>').join('')+'</div>':'')+
    (row.note?'<small class="f-note">'+esc(row.note)+'</small>':'')+'</div>';
 }
 function selector(control){
  const {key,label,values,index}=control;
  if(!values.length)return '';
  const options=values.map((v,i)=>'<option value="'+i+'"'+(i===index?' selected':'')+'>'+esc(v)+'</option>').join('');
  return '<label class="f-selector"><span>'+esc(label)+'</span><span class="f-choice"><select data-factpick="'+key+'" aria-label="'+esc(label)+'">'+options+'</select>'+ico('ChevronDown',16)+'</span></label>';
 }
 function blockHtml(g,i){
  const content=(g.hint?'<p class="f-hint">'+esc(g.hint)+'</p>':'')+(g.pickers?.length?'<div class="f-choices">'+g.pickers.map(selector).join('')+'</div>':'')+
   (g.intro||[]).map(item=>'<p class="f-context"><b>'+esc(item.title)+'</b> '+esc(item.body)+'</p>').join('')+
   (g.lines.length?'<div class="f-lines">'+g.lines.map(rowHtml).join('')+'</div>':'<p class="f-absent">'+esc(g.empty||'No matching figures are indexed for this record.')+'</p>');
  return '<details class="f-block" data-factblock="'+i+'" '+(g.closed?'':'open')+'><summary><span>'+esc(g.name)+(g.suffix?'<small>'+esc(g.suffix)+'</small>':'')+'</span>'+ico('ChevronDown',17)+'</summary>'+content+'</details>';
 }
 function sheet(r,model){
  const columns=['Appraisal ID','Medicine','Agency','Record date','Scope','Topic','Field','Unit','Value','Status','PDF page','Table','Source','Second source','Notes'];
  const rows=[columns];
  if(model.notice)rows.push([r.ref,r.brand,r.agency,model.date||r.day,model.scope,'Scope','Source context','',model.notice,model.origin,'','',model.url,'','']);
  if(model.indication)rows.push([r.ref,r.brand,r.agency,r.day,model.scope,'Clinical decision','Indication','',model.indication,r.outcome,'','',r.url,'','']);
  for(const g of model.groups){
   const push=(label,unit,v,status,s,note,second)=>rows.push([r.ref,r.brand,r.agency,model.date||r.day,model.scope,g.name,label,unit,v,status,s?.page,s?.table,sourceHref(s)||model.url,sourceHref(second),note]);
   for(const p of g.pickers||[])if(p.values.length)push(p.label,'',p.values[p.index],model.origin,null,'');
   for(const c of g.intro||[])push(c.title,'',c.body,model.origin,null,'');
   for(const row of g.lines){
    for(const item of row.items){
     const s=row.src;
     const status=cmissing(item.value)?item.status||missing:item.signed?'Calculated':(item.status||s?.check||model.origin);
     push(join(row.title,item.label),item.unit,item.value??'',status,s,join(row.note,g.hint),row.second);
    }
   }
   if(!g.lines.length)push(g.name,'','','Not indexed',null,g.empty||'');
  }
  return rows;
 }

 function paint(r,model){
  const full=wide,nav=model.groups.map((g,i)=>'<option value="'+i+'">'+esc(g.name)+'</option>').join('');
  const controls='<div class="f-bar"><div class="f-actions"><label class="f-jump f-choice">'+ico('ListFilter',16)+'<select aria-label="Jump to a section" data-factjump><option value="">Jump to section</option>'+nav+'</select>'+ico('ChevronDown',15)+'</label>'+
    (!full?btn('apopen','Maximize2','Full page','ghost small',r.id):'')+
    nbtn('factfind','Search','Find a field')+btn('factexport','FileSpreadsheet','Excel','outline small')+'</div>'+
    '<div class="f-find" hidden><input type="search" aria-label="Find a field or amount" placeholder="Find a field or amount"><small role="status"></small>'+nbtn('factfind','X','Clear and close field search')+'</div></div>';
  const provenance='<div class="f-origin"><span>'+esc(model.origin)+'</span>'+link(model.url,model.sourceName,'textlink','FileText')+'</div>';
  const contextHtml='<div class="f-scope">'+(model.badge?'<span>'+esc(model.badge)+'</span>':'')+'<b>'+esc(model.title)+'</b></div>';
  const note=model.notice?'<div class="f-notice">'+ico('Info',16)+'<span>'+esc(model.notice)+'</span></div>':'';
  const clinical=(!r.de&&model.full)?'<div class="f-indication">'+excerpt(model.indication,140)+'</div>':'';
  const sections=model.groups.map(blockHtml).join('');
  return controls+contextHtml+clinical+note+sections+provenance+
   '<div class="f-end">'+(r.international?btn('section','BookText','Source documents','outline small','Sources'):model.full?econJump(r):btn('section','BookText','Economic evidence','outline small','Economics'))+
   '<button data-act="facttop" class="textlink">Back to top</button></div>';
 }
 const optionsFor=(list,state,k,fallback=0)=>list[state[k]]!=null?state[k]:fallback;
 const deMain=(a,p)=>a?.sources?.find(s=>s.resolution===p)||a?.sources?.[0]||{};
 const simpleDate=v=>v?fmtDate(v):'Date unavailable';
 function groupCovers(v,target){
  const raw=String(v||'All').trim().toLowerCase(),g=String(target||'All').trim().toLowerCase();
  if(raw==='all'||g===raw)return true;
  const range=raw.match(/^([a-z])[–-]([a-z])$/);
  if(range)return g.length===1&&g>=range[1]&&g<=range[2];
  return raw.split(/\s*(?:,|\+|\band\b|&)\s*/).includes(g);
 }
 const deLabel=t=>t==='All'?'All patients':'Group '+t;
 const priceBounds=(a,b)=>range(a,b).map(i=>({...i,precise:true}));
 const signedBounds=(a,b)=>{
  const out=[];
  if(valid(a.low)&&valid(b.low))out.push(amount('Low − low',diff(a.low,b.low),{precise:true,signed:true}));
  if(valid(a.high)&&valid(b.high)&&(a.high!==a.low||b.high!==b.low))out.push(amount('High − high',diff(a.high,b.high),{precise:true,signed:true}));
  if(out.length===1&&a.low===a.high&&b.low===b.high)out[0].label='';
  return out;
 };
 function chooseComparator(list,left,pop){
  if(!list.length)return 0;
  const comparator=norm(pop?.comparator),parts=norm(left?.option).split(/\s*\+\s*/).filter(Boolean);
  const score=row=>{
   const s=norm(row.option),other=s.split(/\s*\+\s*/).filter(Boolean);
   const common=other.filter(t=>parts.includes(t)).length;
   return (s&&s===comparator?100:s&&comparator.startsWith(s+' ')?35:other[0]&&comparator.startsWith(other[0]+' ')?24:0)+
    (s&&s===parts.slice(1).join(' + ')?45:0)+(common?common*4-Math.abs(other.length-parts.length):0);
  };
  return list.reduce((best,row,i)=>score(row)>score(list[best])?i:best,0);
 }
 function sameRegimen(a,b){return a&&b&&a.arm===b.arm&&a.option===b.option&&a.period===b.period&&a.group===b.group}
 function germany(r,a,state){
  const groups=[],allDates=unique(['populations','annual','consumption','packs','preparation','services'].flatMap(k=>a[k].map(t=>t.resolution)));
  const di=optionsFor(allDates,state,'decision'),date=allDates[di]||a.decision_date;
  const doc=deMain(a,date);
  const inDate=v=>!v.resolution||v.resolution===date;
  const pops=a.populations.filter(inDate);
  // A cost table may cover more than one group, or use a finer split than the population section.
  const labels=unique([...pops.map(p=>p.group),...a.annual.filter(inDate).map(x=>x.group).filter(g=>g&&g!=='All'&&!pops.some(p=>groupCovers(g,p.group)))]);
  const pi=optionsFor(labels,state,'pop'),sub=labels[pi]||'All';
  const covered=pops.filter(x=>x.group===sub),pop=covered[0];
  const filtered=k=>a[k].filter(x=>inDate(x)&&groupCovers(x.group,sub));
  const src=(v,page=v.page)=>({url:costSource(a,v)._url,page,check:typeof v.check==='string'?v.check:''});
  const controls=[];
  if(allDates.length>1)controls.push(pick('decision','Resolution',allDates.map(d=>join(simpleDate(d),deMain(a,d).role)),di));
  if(labels.length>1)controls.push(pick('pop','Patient group',labels.map(t=>join(deLabel(t),ell(pops.find(x=>x.group===t)?.population,86))),pi));
  const popLines=[];
  for(const p of covered){
   popLines.push(line('Added benefit',[slot('',p.benefit)],p.decision_page?src(p,p.decision_page):{},p.certainty?'Certainty · '+p.certainty:'',true));
   popLines.push(line('Patient estimate',range(p.patients_low,p.patients_high,'patients'),src(p),join(p.count_basis,p.note)));
   if(p.population)popLines.push(line('Population',[slot('',p.population)]));
   if(p.comparator)popLines.push(line('Decision comparator',[slot('',p.comparator)]));
  }
  groups.push(group('Benefit and population',popLines,{pickers:controls,empty:'No separate patient estimate or decision for this cost group. See Clinical for subgroup findings.'}));
  const prices=filtered('packs'),cons=filtered('consumption'),preps=filtered('preparation'),services=filtered('services');
  const costRows=filtered('annual'),periods=unique(costRows.map(x=>x.period||'Unspecified')).sort((a,b)=>Number(b==='Year 1')-Number(a==='Year 1'));
  const ti=optionsFor(periods,state,'period'),period=periods[ti];
  const inPeriod=v=>(v.period||'Unspecified')===period;
  const costs=costRows.filter(inPeriod);
  const mains=costs.filter(x=>['Regimen total','Treatment'].includes(x.line_type)),left=mains.filter(x=>x.arm==='Assessed'),right=mains.filter(x=>x.arm==='Comparator');
  const li=optionsFor(left,state,'left'),A=left[li],ri=optionsFor(right,state,'right',chooseComparator(right,A,pop)),B=right[ri];
  const pair=[A,B].filter(Boolean);
  const choiceTitle=x=>join(x.option||x.item,'p. '+(x.page||dash),x.group!==sub?deLabel(x.group):'',x.note&&ell(x.note,45));
  const armSelectors=[];
  if(periods.length>1)armSelectors.push(pick('period','Cost period',periods,ti));
  if(left.length>1)armSelectors.push(pick('left','Assessed regimen',left.map(choiceTitle),li));
  if(right.length>1)armSelectors.push(pick('right','Cost comparator',right.map(choiceTitle),ri));
  const costLine=(x,title,em=false)=>line(title,priceBounds(x.low,x.high),src(x),join(x.status!=='Published'?x.status:'',x.note),em);
  const mainRows=pair.map(x=>costLine(x,join(x.arm,x.option||x.item),true));
  if(A&&B){
   const values=signedBounds(A,B);
   if(values.length){
    const delta=line('Difference · assessed minus comparator',values,src(A),values.length>1?'Calculated from corresponding endpoints. These are paired differences, not a range.':'Calculated from the two published drug amounts.');
    delta.second=src(B);mainRows.push(delta);
   }
  }
  groups.push(group('Drug costs and difference',mainRows,{pickers:armSelectors,suffix:join(period,'Per patient'),empty:'No comparable drug total is indexed for this selection. Review individual lines below.',hint:armSelectors.some(p=>p.key==='right')?'Choose a priced comparator for this calculation. The decision comparator is listed above.':''}));
  const match=row=>pair.some(x=>sameRegimen(x,row));
  const detailLines=costs.filter(x=>!mains.includes(x)&&x.line_type!=='Additional SHI');
  const activeDetails=detailLines.filter(match);
  const armName=x=>join(x.arm,x.item||x.option);
  if(activeDetails.length)groups.push(group('Drug components',activeDetails.map(x=>costLine(x,armName(x))),{hint:'Published totals are kept even when the rounded components differ.'}));
  const others=costs.filter(x=>!pair.includes(x)&&!activeDetails.includes(x)&&x.line_type!=='Additional SHI');
  const alt=others.filter(x=>mains.includes(x)),otherComponents=others.filter(x=>!mains.includes(x));
  if(alt.length)groups.push(group('Other regimens',alt.map(x=>costLine(x,join(x.arm,x.option||x.item))),{closed:true,suffix:join(period,alt.length+' lines')}));
  if(otherComponents.length)groups.push(group('Other drug lines',otherComponents.map(x=>costLine(x,join(x.arm,x.option,x.line_type,x.item))),{closed:true,suffix:join(period,otherComponents.length+' lines')}));
  const selectedFirst=xs=>[...xs].sort((a,b)=>Number(match(b))-Number(match(a)));
  const priority=row=>pair.some(x=>x.arm===row.arm&&[row.drug,row.product,row.treatment].some(t=>t&&norm(x.option).split(/\s*\+\s*/).includes(norm(t))));
  const ranked=xs=>[...xs].sort((a,b)=>Number(priority(b))-Number(priority(a)));
  const usageLines=ranked(cons).map(x=>{
   const more=[];
   if(valid(x.days_low)||valid(x.days_high))more.push('Treatment days '+showRange(x.days_low,x.days_high));
   return line(join(x.arm,x.treatment,x.dose),range(x.qty_low,x.qty_high,x.unit||'units'),src(x,consumptionPage(r.id,x)),join(x.period,x.unit,x.frequency,...more,x.note));
  });
  const packLines=ranked(prices).map(x=>{
   const fields=[['Before rebates','before'],['§130 pharmacy','rebate_130'],['§130a manufacturer','rebate_130a'],['After rebates','after']].map(([l,k])=>slot(l,x[k],'€/pack',{precise:true}));
   const size=String(x.presentation||'').match(/^(\d+)\s*(?:(?:units?|tablets?|capsules?|vials?)\b|×)/i);
   if(size)fields.unshift(slot('Pack size',Number(size[1]),'units'));
   return line(join(x.arm,x.product,x.presentation),fields,src(x),join(x.basis,x.note));
  });
  if(cons.length||prices.length){
   groups.push(group('Consumption and pack size',usageLines,{suffix:'Quantity per patient by period',hint:'Pack sizes and strengths appear with the prices below.'}));
   groups.push(group('Pack prices and rebates',packLines,{suffix:'Per pack · statutory deductions shown separately'}));
  }
  const extra=selectedFirst(costs.filter(x=>x.line_type==='Additional SHI'));
  const extraRows=extra.map(x=>costLine(x,join(x.arm,x.option),match(x)));
  for(const x of services){
   const f=[];
   if(valid(x.unit_price))f.push(slot('Per unit',x.unit_price,'€/unit',{precise:true}));
   if(valid(x.qty_low)||valid(x.qty_high))f.push(slot('Quantity',showRange(x.qty_low,x.qty_high)));
   if(valid(x.low)||valid(x.high))f.push(...priceBounds(x.low,x.high));
   if(!f.length)f.push(slot('',x.note||x.frequency||missing));
   extraRows.push(line(join(x.arm,x.therapy,x.service,x.code),f,src(x),f[0].label?join(x.frequency,x.note):''));
  }
  groups.push(group('Additional SHI services',extraRows,{suffix:'Separate from drug costs',closed:!extraRows.length}));
  const prepLines=ranked(preps).map(x=>{
   const f=[slot('Fee per unit',x.unit_price,'€/unit',{precise:true}),slot('Count · low',x.count_low,'per year'),slot('Count · high',x.count_high,'per year'),
    slot('Annual · low',x.low,'€/year',{precise:true}),slot('Annual · high',x.high,'€/year',{precise:true})];
   return line(join(x.arm,x.drug,x.phase&&x.phase!==x.drug?x.phase:''),f,src(x),join(x.service,x.per_cycle?x.per_cycle+' per cycle':'',x.note));
  });
  groups.push(group('Preparation fees',prepLines,{suffix:'Per patient, by drug and phase',closed:!prepLines.length}));
  if(!cons.length&&!prices.length)groups.push(group('Pack prices, rebates and use',[],{closed:true,empty:'No pack or consumption lines are indexed for this selection. Check the resolution for a separate price table.'}));
  const reviews=a.review.filter(inDate).map(x=>line(x.area||'Check',[slot('',x.finding)],src(x),x.use));
  if(doc.note)reviews.unshift(line('Source note',[slot('',doc.note)],cite(doc)));
  if(reviews.length)groups.push(group('Source notes',reviews,{closed:true}));
  const notice=join(doc.role&&doc.role!=='Final decision'?doc.role:'',date!==r.day?simpleDate(date):'',doc.price_date?'Prices at '+simpleDate(doc.price_date):'',doc.price_basis);
  return {groups,full:true,url:doc.url,date,scope:join(deLabel(sub),period,A?.option,B?.option),sourceName:'Resolution',origin:a.hand?'Hand-coded':'Platform extraction',title:deLabel(sub),badge:'G-BA',notice};
 }
 function showRange(lo,hi){return lo===hi?numeric(lo):numeric(lo)+' – '+numeric(hi)}
 // The source files sometimes give a span covering frequency and quantity on adjacent pages.
 function consumptionPage(id,x){
  if(id==='D-155'&&x.resolution==='2015-07-16'&&x.page==='8–9')return 9;
  if(id==='D-168'&&x.resolution==='2015-11-05'&&x.page==='14–15'&&x.treatment==='Safinamide')return 15;
  if(id==='D-168'&&x.resolution==='2015-11-05'&&x.page==='15–16'&&x.treatment==='Entacapone')return 16;
  return x.page;
 }
 // These anchors point to the committee's conclusion or the two-arm table, which may be on different pages.
 // Match both the opinion date and ID so a later reappraisal cannot inherit an earlier page.
 const pagesByOpinion={
  'CT-19557':['2022-05-10',5], 'CT-19944':['2023-05-23',5],
  'CT-18782':['2021-02-09',5,16], 'CT-19842':['2022-10-11',6],
  'CT-21275':['2025-10-07',6], 'CT-19833':['2022-08-30',8]
 };
 function disclose(x,field){
  if(valid(x[field]))return 'Reported';
  if(['Masked','Bundled'].includes(x.status))return x.status;
  const note=x.notes||'',cat=x.category||'';
  if(/blank intervention values masked|combination amount masked|intervention acquisition, adverse event and symptom amounts are masked/i.test(note)&&field==='a_eur')return 'Masked';
  if(/acquisition and administration masked/i.test(note)&&/^(acquisition|administration)$/i.test(cat))return 'Masked';
  return missing;
 }
 function france(r,g,state){
  const op=econ.opinions[r.id],url=op.url,groups=[],head=g.opinion?.[0]||{},models=g.model_result||[],ratios=g.icer||[];
  const anchors=pagesByOpinion[r.id],checked=op.hand&&op.date===anchors?.[0];
  const source=(x,page=x.page,table=x.table)=>({url,page,table:tabName(table),check:x.check});
  const mainIndex=models.findIndex(m=>['Conclusion','LY only'].includes(m.use)&&[m.cost_a,m.qaly_a,m.icer_qaly,m.icer_ly].some(valid));
  const index=optionsFor(models,state,'model',Math.max(0,mainIndex)),m=models[index]||{};
  const lifeOnly=ratios.length>0&&ratios.every(x=>x.outcome_unit==='Life-year');
  const conclusion=checked?anchors[1]:head.page||ratios[0]?.page||String(head.notes||'').match(/^Pp?\.\s*(\d+)/i)?.[1];
  const decision=head.icer_interpretable==='No'?'No':head.icer_interpretable==='Yes'?(lifeOnly?'Yes, life-years only':'Yes'):
   ratios.some(v=>valid(v.icer))?(lifeOnly?'Life-year ICER indexed':'Numerical ICER indexed'):'Check conclusion';
  const sourceNote=head.icer_interpretable?'': 'Retention needs confirmation in the CEESP opinion.';
  const horizon=head.time_horizon;
  const time=valid(horizon)||/^\d+([.,]\d+)?$/.test(horizon)?Number(String(horizon).replace(',','.')):horizon;
  const infoLines=[
   line('Numerical ICER retained by CEESP?', [slot('',decision)],source(head,conclusion),sourceNote,true),
   line(head.icer_interpretable==='No'?'Sponsor model':'Model',[
    slot(valid(time)?'Horizon · years':'Time horizon',time,valid(time)?'years':''),slot('Discount rate',head.discount_rate,'%')],source(head,conclusion),join(head.model_type,head.perspective&&head.perspective!=='Other'?head.perspective:'',head.reservation_level?head.reservation_level+' reservation level':'')),
  ];
  if(head.notes)infoLines.push(line('Committee context',[slot('',head.notes)],source(head,conclusion)));
  groups.push(group('Conclusion and time horizon',infoLines));
  const splitSource=checked&&anchors[2]&&models.length===1,modelSrc=source(m,splitSource?anchors[2]:m.page,m.table);
  const useName=({Conclusion:'Conclusion',Supporting:'Supporting analysis','No conclusion':'No CEESP conclusion',Rejected:'Sponsor analysis · rejected','LY only':'Life-years only','HAS scenario':'HAS scenario'})[m.use]||m.use;
  const modelPick=models.length>1?[pick('model','Analysis and comparator',models.map((v,i)=>join(i+1,v.use,v.analysis,v.treatment_a,v.comparator_b,v.page?'p. '+v.page:'')),index)]:[];
  const intro=m.treatment_a||m.comparator_b?[context('Index',m.treatment_a||missing),context('Comparator',m.comparator_b||missing)]:[];
  const modelRows=[];
  const modelHint=[];
  if(models.length){
   const hasDiscount=checked||(/discounted|actualisé/i.test(m.analysis+' '+m.notes)&&!/undiscounted|not discounted|non actualis/i.test(m.analysis+' '+m.notes));
   for(const [prefix,label,unit] of [['cost','Total cost','€'],['qaly','QALYs','QALYs'],['ly','Life years','LY']]){
    const delta=m['delta_'+prefix],a=m[prefix+'_a'],b=m[prefix+'_b'];
    const measures=[slot('Index',a,unit),slot('Comparator',b,unit)];
    if(valid(delta))measures.push(slot('Reported Δ',delta,unit));
    else if(valid(a)&&valid(b))measures.push(slot('Calculated Δ',diff(a,b),unit,{signed:true}));
    const data=line(label,measures,modelSrc);
    if(splitSource)data.second=source(m);
    modelRows.push(data);
   }
   modelRows.push(line('Printed ICER',[slot('Per QALY',m.icer_qaly,'€/QALY'),slot('Per life year',m.icer_ly,'€/LY')],modelSrc,
    join((m.use==='Rejected'||head.icer_interpretable==='No')?'Sponsor figures were not retained by CEESP.':lifeOnly&&valid(m.icer_qaly)?'The conclusion lists a life-year ratio only.':'',m.notes),true));
   if(hasDiscount)modelHint.push('Discounted results.');
   modelHint.push('Δ is index minus comparator. Calculated differences use rounded arm values. ICERs are transcribed.');
  }
  groups.push(group('Model results and ICER',modelRows,{suffix:join(useName,ell(m.analysis,110)),intro,pickers:modelPick,hint:modelHint.join(' '),empty:'Arm-level outcomes are not indexed. Check the economic opinion.'}));
  const idFor=(x)=>[norm(x.treatment_a),norm(x.comparator_b)].join('|');
  const paired=(g.cost_by_arm||[]).filter(x=>idFor(x)===idFor(m));
  const rest=(g.cost_by_arm||[]).filter(x=>idFor(x)!==idFor(m));
  function costs(rows,other=false){
   const result=[],shown=new Set();
   for(const x of rows){
    const fields=[slot('Index',x.a_eur,'€',{status:disclose(x,'a_eur')}),slot('Comparator',x.b_eur,'€',{status:disclose(x,'b_eur')})];
    if(valid(x.delta_eur))fields.push(amount('Reported Δ',x.delta_eur));
    const table=checked&&r.id==='CT-21275'&&x.page===65?'T61':checked&&r.id==='CT-19833'&&x.page===55?'T27':x.table;
    const note=shown.has(x.notes)?'':x.notes;
    shown.add(x.notes);
    const disclosure=/acquisition/i.test(x.category)?'Index amount · '+disclose(x,'a_eur'):'';
    result.push(line(x.category,fields,source(x,x.page,table),join(other?join(x.treatment_a,'vs '+(x.comparator_b||missing)):'',disclosure,note),/^total\b/i.test(x.category)));
   }
   return result;
  }
  groups.push(group('Cost centres and disclosure',costs(paired),{hint:paired.length?'Per patient for the named arms. Each table retains its own totals and assumptions.':'',empty:rest.length?'No exact arm-name match. Other cost tables are listed separately.':'No cost breakdown is indexed for these arms.'}));
  if(rest.length)groups.push(group('Other cost tables',costs(rest,true),{closed:!!paired.length,suffix:rest.length+' lines · check treatment names'}));
  const packs=(g.pack_price||[]).map(x=>{
   const fields=[['HT','ht_eur'],['TTC','ttc_eur'],['With fees','with_fees_eur']].filter(([,k])=>valid(x[k])).map(([l,k])=>slot(l,x[k],'€/pack',{precise:true,status:x.status}));
   if(!fields.length)fields.push(slot('Price status',x.status||missing));
   return line(join(x.treatment,x.presentation),fields,source(x),join(fields[0].unit?x.status:'',x.notes));
  });
  groups.push(group('Pack and vial prices',packs,{hint:packs.length?'HT excludes tax. TTC includes tax. With fees includes dispensing charges.':'',closed:!packs.length}));
  if(g.dispensing_fee?.length){
   groups.push(group('Dispensing fees',g.dispensing_fee.map(x=>{
    const values=['fee_1','fee_2','fee_3','fee_4','total_eur'].filter(k=>valid(x[k])).map((k,i)=>amount(k==='total_eur'?'Total':'Fee '+k.slice(-1),x[k],{precise:true}));
    return line(join(x.treatment,x.charge_basis),values.length?values:[slot('',missing)],source(x),join(x.total_basis,x.notes));
   }),{closed:true}));
  }
  const moreCosts=[...(g.annual_cost||[]).map(x=>line(join(x.treatment,'Annual',x.cost_basis),[slot('',x.annual_eur,'€/year',{status:x.status})],source(x),join(x.status,x.notes))),
   ...(g.treatment_input||[]).map(x=>line(join(x.drug_or_regimen,x.unit_or_period),[amount('',x.amount_eur,{status:x.status})],source(x),join(x.status,x.notes))),
   ...(g.care_cost||[]).map(x=>line(join(x.category,x.service,x.cost_basis),[amount('',x.amount_eur)],source(x),x.notes))];
  if(moreCosts.length)groups.push(group('Treatment and care inputs',moreCosts,{closed:true,suffix:moreCosts.length+' cost lines'}));
  const probability=(g.probability||[]).map(x=>line(join(x.strategy,x.statement),[slot('Probability',valid(x.probability)?Number((Math.abs(x.probability)<=1?100*x.probability:x.probability).toFixed(6)):null,'%'),slot('Threshold · '+(x.per_outcome||'€'),x.threshold_eur,x.per_outcome||'€')],source(x),x.notes));
  if(probability.length)groups.push(group('Willingness to pay',probability));
  const scenarios=(g.scenario||[]).map(x=>{
   const v=x.result,u=x.result_unit||'';
   const value=u.startsWith('%')&&valid(v)?pct(v):v;
   return line(join(x.variable,x.scenario,valid(x.price_change)?pct(x.price_change):''),[slot(u,value,u)],source(x),x.notes);
  });
  groups.push(group('Scenarios and price changes',scenarios,{closed:!scenarios.length||scenarios.length>18,suffix:scenarios.length?scenarios.length+' scenarios':'',hint:scenarios.length?'Each result keeps the unit and assumptions of its own analysis.':''}));
  if(g.cost_range?.length){
   const bounds=g.cost_range.map(x=>{
    const f=[['Base','base_eur'],['Low','low_eur'],['High','high_eur'],['ICER · low','icer_low'],['ICER · high','icer_high']].filter(([,k])=>valid(x[k])).map(([label,k])=>amount(label,x[k]));
    return line(join(x.item,x.input_basis),f.length?f:[slot('',missing)],source(x),x.notes);
   });
   groups.push(group('Sensitivity bounds',bounds,{closed:true}));
  }
  if(ratios.length)groups.push(group('Ratios in the opinion',ratios.map(x=>line(join(x.comparator,x.population),[slot('Per '+(x.outcome_unit||'outcome'),x.icer,'€/'+(x.outcome_unit||'outcome'))],source(x),x.notes)),{closed:true}));
  if(g.pricing_review?.length)groups.push(group('Methodological concerns',g.pricing_review.map(x=>line(join(x.issue,x.source_type),[slot('',x.finding)],source(x),x.implication)),{closed:true}));
  return {groups,full:true,date:op.date,scope:join(m.use,m.analysis,m.treatment_a,m.comparator_b),title:simpleDate(op.date),badge:'HAS · CEESP',notice:op.hand?'':'Platform extraction. Confirm the conclusion and the selected analysis in the opinion.',url,sourceName:'Economic opinion',origin:op.hand?'Hand-coded':'Platform extraction'};
 }
 // Records without a detailed economic file retain their clinical result, prices and original passages.
 function marketFacts(r,d){
  const url=r.url,groups=[],src={url,table:'Source'};
  const text=(label,value,ref={},note='',highlight=false)=>line(label,[slot('',value)],ref,note,highlight);
  const rows=[text('Outcome or status',r.outcome,src,d.decision_reasoning,true),
              text(r.kind==='Reimbursement listing'?'Conditions preview':'Indication or scope',summary(r,d))];
  if(d.comparator)rows.push(text('Comparator',d.comparator));
  if(d.patient_population)rows.push(text('Population',d.patient_population));
  if(d.decision_raw)rows.push(text('Source excerpt',d.decision_raw,{...src,page:d.source_excerpt_page}));
  groups.push(group(r.procedure,rows));
  // What the record's own documents say (d.evidence): the decision, then the headline findings.
  const ev=d.evidence?.items||[];
  if(ev.length){
   const from=v=>{const [u,type]=d.evidence.docs[v.d]||[];return {url:u,page:v.g,table:type}};
   const item=v=>text(v.n||EV_LABELS[v.f],evFigure(v)||evSays(v),from(v),evFigure(v)?evSays(v):'',v.f==='decision');
   const decided=ev.filter(v=>v.f==='decision');
   const pick=[['benefit_rating',2],['efficacy',3],['icer',2],['budget_impact',1],['price',1],['treatment_cost',1],['condition',2],['uncertainty',2]]
    .flatMap(([f,n])=>ev.filter(v=>v.f===f&&(evFigure(v)||evSays(v))).slice(0,n));
   groups.push(group('From the documents',[...decided,...pick].map(item),{hint:num(ev.length)+' items read from the agency’s documents, each with its page. Evidence'+(evItems(d,EV_ECONOMIC).length?' and Economics list':' lists')+' them all.',suffix:num(ev.length)+' items'}));
  }
  const grading=[['Therapeutic need',d.therapeutic_need],['Added therapeutic value',d.added_benefit_assessment],['Quality of evidence',d.evidence_grade]].filter(x=>x[1]);
  if(grading.length)groups.push(group('Innovation criteria',grading.map(([k,v])=>text(k,v,src)),{hint:'Grades retain the language of the Italian assessment.'}));
  if(d.prices?.length){
   groups.push(group('Reimbursement prices',d.prices.map(p=>line(p.brand_name+' · '+p.setting,
    [amount('Public price',p.public_eur,{precise:true}),amount('Base',p.base_eur,{precise:true})],{url:p.source_url,table:'Register'},
    join('INAMI '+p.inami_code,p.pack_fr||p.presentation,p.category&&'Category '+p.category,p.price_date&&'Price date '+fmtDate(p.price_date)))),
    {hint:d.price_basis||'Prices per listed unit. Check the presentation and setting.',closed:d.prices.length>5,suffix:num(d.prices.length)+' lines'}));
  }
  const identity=[['Agency',r.fullName],['Record type',r.kind],['Date basis',r.dateBasis],['Source reference',d.source_locator],
   ['ATC',d.atc_codes],['Report title',d.source_title],['Procedure',d.procedure_id],['Dossier',d.dossier_id],['Publication',d.publication_id],
   ['Publication date',d.publication_date],['Start or meeting date',d.procedure_start_date],['Valid until',d.valid_until],['Manufacturer',d.manufacturer],
   ['Source coverage',d.source_detail_status],['Quality note',d.data_quality_note]];
  groups.push(group('Source details',identity.filter(x=>x[1]).map(([k,v])=>text(k,v))));
  return {groups,title:r.kind,badge:r.agency,url,sourceName:'Official source',date:r.day,scope:r.ref,origin:d.source_detail_status||'Register entry',notice:d.methodology_note};
 }
 function partial(r,d,failed=false){
  if(r.international)return marketFacts(r,d);
  const groups=[],url=r.url;
  if(r.de){
   const pg=d.passages?.find(p=>p[0]?.startsWith('Decision'));
   const dec=pg?{url:pg[3],page:pg[1]}:{url};
   const lines=[line('Added benefit',[slot('',r.outcome)],dec,'',true),line('Patient estimate',range(null,null,'patients'),{},'No numerical group estimate indexed.')];
   for(const x of d.groups||[])lines.push(line(x.patient_subgroup||'Subgroup '+x.subgroup_id,[slot('',x.benefit_extent)],{},join(x.certainty_raw,x.benefit_comparator)));
   groups.push(group('Benefit and population',lines));
   const costs=(d.costs||[]).map(x=>line(join(x[1],x[0]||'Treatment'),priceBounds(x[2],x[3]),{url:x[9],page:x[4],table:x[7]?'Table '+x[7]:'',check:x[8]},x[5]&&simpleDate(x[5])));
   groups.push(group('Extracted treatment costs',costs,{hint:costs.length?'Check the treatment, period and subtotal against each cited page. These lines are not combined.':'',closed:!costs.length}));
   groups.push(group('Pack prices, rebates and use',[],{closed:true}));
   groups.push(group('SHI and preparation fees',[],{closed:true,empty:'Separate fees have not been classified. See any extracted cost lines and the original resolution.'}));
  }else{
   const clinical=[line(r.procedure==='Early access'?'Access decision':'Committee opinion',[slot('',r.outcome)],{url},join(r.smr?'SMR '+r.smr:'',r.asmr?'ASMR '+r.asmr:''),true)];
   clinical.push(line('Indication',[slot('',summary(r,d))]));
   groups.push(group('Clinical decision',clinical));
   const prices=[];
   if(valid(d.public_pack_price_min_EUR)||valid(d.public_pack_price_max_EUR))prices.push(line('Public pack price',priceBounds(d.public_pack_price_min_EUR,d.public_pack_price_max_EUR),{},join(d.price_snapshot_date?fmtDate(d.price_snapshot_date):'',d.price_basis,'Separate from model prices.')));
   const passages=(d.econ||[]).map(x=>line(x[0],[slot(x[2],x[1],x[2]||'')],{url:x[7],page:x[3],check:x[6]},x[4]));
   const items=[line('Time horizon',[slot('',null)]),line('Discounted costs',[amount('Index',null),amount('Comparator',null)]),line('QALYs',[slot('Index',null),slot('Comparator',null)]),line('Life years',[slot('Index',null),slot('Comparator',null)]),line('Printed ICER',[slot('Per QALY',null),slot('Per life year',null)])];
   groups.push(group('CEESP model results',items,{closed:true,suffix:'No structured economic opinion linked',hint:'Dashes indicate missing data in the index. They do not establish what the agency reported.'}));
   groups.push(group('Pack prices',prices,{closed:!prices.length}));
   if(passages.length)groups.push(group('Economic passages',passages,{hint:'Unclassified extracts can include scenarios or thresholds. See Economics for the underlying text.'}));
  }
  return {groups,title:r.de?'Resolution summary':'Appraisal summary',badge:r.agency,url,sourceName:'Agency record',date:r.day,scope:r.ref,origin:'Workbook extract',notice:failed?'Detailed figures could not load. Reload to try again.':r.de?'Detailed cost tables are unavailable. Check any extracted amounts in the resolution.':null};
 }
 function make(r,d,data,state,failed=false){
  if(!data)return partial(r,d,failed);
  if(r.de)return germany(r,data,state);
  return {...france(r,data,state),indication:r.brief?.[0]||econ.opinions[r.id].base?.population||summary(r,d)};
 }
 let pending;
 async function lookup(r){
  if(r.de){
   if(!econ.de.includes(r.id))return null;
   if(hist.source)return hist.source[r.id];
   if(!pending)pending=unpack('history').catch(err=>{pending=null;throw err});
   return (await pending)[r.id];
  }
  const op=econ.opinions[r.id];return op?loadStudy(op):null;
 }
 let current;
 function body(r,d,data,failed){
  const id=r.id;
  if(!current||current.r.id!==id)current={state:{}};
  Object.assign(current,{r,d,data,failed});
  current.model=make(r,d,data,current.state,failed);
  const basic=overview(r,d);
  const inner=paint(r,current.model);
  return '<div class="f-sheet">'+inner+'</div>'+
    (failed?btn('retrydetail','RotateCcw','Retry detailed figures','outline small'):'')+
    '<div class="f-original">'+folded(r.international?'Original record':'Decision and background',basic,!data&&r.de)+'</div>';
 }
 function change(el){
  const host=el.closest('.f-sheet');if(!host||!current||current.r.id!==selected)return;
  const scroller=host.closest('.detailbody');
  if(el.hasAttribute('data-factjump')){
   if(!$('.f-find',host).hidden)endSearch(host);
   if(el.value==='')return;
   const target=$('[data-factblock="'+el.value+'"]',host);
   el.value='';if(!target)return;
   target.open=true;
   const offset=target.getBoundingClientRect().top-$('.f-bar',host).getBoundingClientRect().bottom;
   scroller.scrollTop+=offset-6;$('summary',target).focus({preventScroll:true});return;
  }
  const key=el.dataset.factpick;
  if(!$('.f-find',host).hidden)endSearch(host);
  const previous=el.getBoundingClientRect().top,open=new Map($$('details',host).map(t=>[$('summary>span',t).firstChild.textContent,t.open]));
  const {r,d,data,state}=current;
  if(key==='decision')delete state.pop;
  if(['decision','pop'].includes(key))delete state.period;
  if(['decision','pop','period'].includes(key))delete state.left;
  if(['decision','pop','period','left'].includes(key))delete state.right;
  state[key]=Number(el.value);
  current.model=make(r,d,data,state);
  host.innerHTML=paint(r,current.model);
  for(const block of $$('details',host)){
   const name=$('summary>span',block).firstChild.textContent;
   if(open.has(name))block.open=open.get(name);
  }
  const updated=$('[data-factpick="'+key+'"]',host);
  if(updated){scroller.scrollTop+=updated.getBoundingClientRect().top-previous;updated.focus({preventScroll:true})}
 }
 document.addEventListener('change',ev=>{if(ev.target.matches('[data-factpick],[data-factjump]'))change(ev.target)});
 function filterRows(host,q){
  const words=norm(q).split(' ').filter(Boolean);
  let count=0;
  for(const block of $$('[data-factblock]',host)){
   const rows=$$('.f-row',block);
   const subject=norm($('summary',block).textContent);
   const allRows=words.every(t=>subject.includes(t));
   let found=0;
   for(const row of rows){
    const str=norm(subject+' '+Array.from(row.querySelectorAll('span:not(:has(*)),small,a')).map(v=>v.textContent).join(' '));
    row.hidden=!(allRows||words.every(t=>str.includes(t)));
    if(!row.hidden)found++;
   }
   if(words.length){
    if(!block.hasAttribute('data-wasopen'))block.dataset.wasopen=block.open?'1':'0';
    block.hidden=!allRows&&!found;block.open=!block.hidden;
   }else{
    block.hidden=false;
    if(block.hasAttribute('data-wasopen')){block.open=block.dataset.wasopen==='1';delete block.dataset.wasopen}
   }
   count+=found;
  }
  $('.f-find small',host).textContent=words.length?(count?num(count)+' match'+(count===1?'':'es'):'No matches'):'';
  host.closest('.detailbody').scrollTop=0;
 }
 function endSearch(host){
  const bar=$('.f-find',host);bar.hidden=true;$('input',bar).value='';filterRows(host,'');
 }
 document.addEventListener('input',e=>{
  if(e.target.matches('.f-find input'))filterRows(e.target.closest('.f-sheet'),e.target.value);
 });
 const commands={
  factfind:(v,el)=>{
   const host=el.closest('.f-sheet'),bar=$('.f-find',host);
   if(bar.hidden){bar.hidden=false;$('input',bar).focus({preventScroll:true})}
   else{endSearch(host);$('[data-factjump]',host).focus({preventScroll:true})}
  },
  factexport:()=>{
   if(!current||selected!==current.r.id)return;
   const rows=sheet(current.r,current.model);
   xlsx(rows,'Emanica_'+current.r.id.replace(/[^A-Za-z0-9-]/g,'_')+'_summary');toast('Summary exported with sources');
  },
  facttop:(v,el)=>{const scroller=el.closest('.detailbody');scroller.scrollTop=0;$('[data-factjump]',scroller)?.focus({preventScroll:true})}
 };
 return {lookup,body,commands,make,sheet,groupCovers,paint,disclose,blockHtml,srcLink,selector,format};
})();
