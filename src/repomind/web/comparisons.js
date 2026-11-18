"use strict";
const $=id=>document.getElementById(id);
const node=(tag,text,cls)=>{const n=document.createElement(tag);if(text!==undefined)n.textContent=text;if(cls)n.className=cls;if(tag==='pre')n.tabIndex=0;return n;};
async function get(url){const r=await fetch(url),body=await r.json();if(!r.ok)throw Error(body.error||'读取失败');return body;}
function detail(title,text){const d=node('details');d.append(node('summary',title),node('pre',text,'code-view'));return d;}
function render(r){const out=$('comparison-result'),real=r.kind==='live_model',sim=r.kind==='protocol_simulation';out.replaceChildren();out.append(node('h2',real?'真实对照结果':sim?'协议模拟验证，没有真实模型':'流程验证'+(r.status==='completed'?'完成，记忆效果尚未测量':'未完成，保留已有证据')),node('p',real&&r.arms.length!==2?'执行未完成，尚未取得完整双组证据。已发生的调用和用量仍保留。':r.verdict.reason,'notice'),node('p','记录 '+r.id+' · '+r.status,'help'));if(r.error&&!real)out.append(node('p',r.error,'notice error'));
if(r.case){
    const order=r.execution_order.map(name=>name==='with_memory'?'注入组':'对照组').join(' → ');
    out.append(node('p',r.case+' · 执行顺序 '+order,'help'));
    if(r.category==='no_memory')out.append(node('p','空记忆对照：两组输入一致，用来观察运行波动。','notice'));
}
const labels={improved:'本案例有改善',equal:'本案例持平',decreased:'本案例下降',mixed:'质量与用量存在取舍',inconclusive:'无法判定',not_measured:'记忆效果未测量'};
out.append(node('p','结论：'+(labels[r.verdict.direction]||'无法判定'),'effect-verdict'),node('p','新模型请求：'+r.new_model_requests+'；实际 Token 与金额：'+(!real?'不适用（未调用模型）':'见各组回执，金额未知'),'help'));
if(real){const calls=r.arms.flatMap(a=>a.request_records||[]),known=calls.filter(c=>c.usage&&c.usage.complete),sum=known.reduce((n,c)=>n+c.usage.total_tokens,0),unknown=r.new_model_requests-known.length;out.append(node('p','已取得完整 usage 的 Token 小计：'+sum+'；用量未知的请求：'+unknown+'。此小计说明已发生调用，不代表双组可比较。','help'));const errors=r.case?[]:calls.filter(c=>c.error_type);if(errors.length)out.append(node('p','停止原因：'+errors.map(c=>c.error_type==='invalid_actions_no_retry'?(typeof c.raw_response==='string'&&!c.raw_response.trim()?'模型返回空白正文，无法执行下一步':'模型动作格式无效'):({transport_failed_no_retry:'请求失败，未自动重试',incomplete_response_no_retry:'模型响应不完整',returned_model_missing_or_changed:'返回模型标识缺失或变化',service_output_budget_violated:'返回输出超过已定预算'}[c.error_type]||'执行异常，详见逐次回执')).join('、')+'。原始响应和用量已保存，没有自动重试。','notice'));if(r.arms.length!==2)out.append(node('p','双组未完整运行，不能计算记忆带来的质量或用量差值。','notice'));}
if(real&&r.case&&r.with_minus_without){
    const delta=r.with_minus_without;
    const usage=delta.total_tokens??'未知';
    out.append(node('p','注入组减对照组：严格完成 '+delta.strict_success+'，检查 '+delta.checks_passed+'，总 Token '+usage+'。','notice'));
}
if(real&&!r.case&&r.arms.length===2){const[a,b]=r.arms;out.append(node('p','组间变化（注入组减不注入组）：检查 '+(b.checks_passed-a.checks_passed)+'；总 Token '+(a.total_tokens==null||b.total_tokens==null?'未知':b.total_tokens-a.total_tokens)+'；耗时 '+(b.elapsed_seconds-a.elapsed_seconds).toFixed(3)+' 秒。单案例和固定顺序不证明稳定收益。','notice'));}
if(r.comparability)out.append(detail('返回模型与可比性核验',JSON.stringify(r.comparability,null,2)));
const conditions=node('section',undefined,'comparison-conditions');conditions.append(node('h3','共同条件'),node('p',r.frozen.source_version+' · 同一任务、工具和预算 · '+(r.initial_files_identical===true?'初始文件摘要一致':'初始一致性尚未核验')),detail('查看任务、预算及冻结条件',JSON.stringify(r.frozen,null,2)));out.append(conditions);
const cols=node('div',undefined,'comparison-columns');for(const a of r.arms){const col=node('article',undefined,'comparison-arm');col.append(node('h3',a.name==='without_memory'?'不注入 RepoMind 记忆':r.category==='no_memory'?'空记忆重复组':'注入已确认记忆'));
if(r.case){
    const reasons={
        blank_response_repeated:'再次收到空白正文',
        blank_correction_request_budget:'收到空白正文时请求预算已耗尽',
        blank_correction_time_budget:'收到空白正文时本组时限已到',
        blank_correction_context_budget:'纠正消息超过上下文预算',
        blank_correction_body_budget:'纠正消息超过正文大小预算'
    };
    const state=a.stop_reason?(reasons[a.stop_reason]||a.stop_reason):'已提交 finish';
    col.append(node('p',state+' · 纠正请求 '+(a.correction_attempted?'已发起':'未发起'),'help'));
}
const dl=node('dl',undefined,'activity-meta');for(const [label,value]of[['严格完成',a.evidence_incomplete?'证据不完整':a.strict_success===1?'通过':'未通过'],['检查通过',a.evidence_incomplete?'尚未核验':a.checks_passed+' / '+a.checks_total],['模型请求',a.model_requests+(sim?'（模拟回合 '+a.simulated_requests+'）':'')],['返回模型',(a.resolved_models||[]).join('、')||'不适用 / 未取得'],['输入 Token',a.input_tokens??'不适用 / 未取得'],['输出 Token',a.output_tokens??'不适用 / 未取得'],['缓存输入',a.cached_input_tokens??'不适用 / 未取得'],['总 Token',a.total_tokens??'不适用 / 未取得'],['金额','未知 / 不适用'],['总耗时',a.elapsed_seconds.toFixed(3)+' 秒'],['动作耗时',a.agent_elapsed_seconds.toFixed(3)+' 秒']])dl.append(node('dt',label),node('dd',value));col.append(dl);
col.append(node('h3','实际记忆输入'));if(!a.memory_input.length)col.append(node('p','[] · 未注入 RepoMind 记忆','help'));for(const f of a.memory_input)col.append(node('p',f.subject+' / '+f.field+' = '+f.value),node('p','来源：'+f.source_id+' · '+f.path,'help'),detail('来源版本与摘要',JSON.stringify(f,null,2)));
col.append(node('p','记忆包 UTF-8 大小：'+a.memory_bytes+' 字节（不是 Token）','help'),node('h3',a.claim.is_model_claim?'模型自述（未作为证据评分）':'脚本说明（没有模型自述）'),node('p',a.claim.text||'未提供'),node('h3','可核对的实际行为'),node('p','已读：'+a.observed.source_reads.join('、')),node('p','已改：'+a.observed.changed_files.join('、')),node('p',a.observed.causal_memory_use,'help'),detail('实际输入文件摘要',JSON.stringify(a.initial_code_hashes,null,2)),detail('最终公开及独立验收回执',JSON.stringify({public:a.final_public,acceptance:a.acceptance},null,2)),detail('命令 / 工具记录',JSON.stringify(a.commands,null,2)),detail('源码差异',a.diff));if(a.request_records)col.append(detail('逐次请求、返回模型及实际 usage',JSON.stringify(a.request_records,null,2)));cols.append(col);}if(real)for(const name of ['without_memory','with_memory']){if(r.arms.some(a=>a.name===name))continue;const empty=node('article',undefined,'comparison-arm');empty.append(node('h3',name==='without_memory'?'不注入 RepoMind 记忆':'注入已确认记忆'),node('p','未启动，未取得测试、行为、耗时或 Token。','notice'),node('p','遵守异常停止规则；没有以零分或零 Token 替代未运行结果。','help'));cols.append(empty);}out.append(cols);
}
async function show(){const id=$('comparison-list').value;if(!id)return;try{render(await get('/api/memory-comparisons/'+id+'?project='+encodeURIComponent($('comparison-project').value)));$('comparison-notice').textContent='';}catch(e){$('comparison-notice').textContent=e.message;}}
async function load(){try{const rows=await get('/api/memory-comparisons?project='+encodeURIComponent($('comparison-project').value));$('comparison-list').replaceChildren();for(const row of rows.items){const o=node('option',row.id+' · '+(row.kind==='live_model'?'真实运行':row.kind==='protocol_simulation'?'协议模拟':'离线流程')+' · '+row.status);o.value=row.id;$('comparison-list').append(o);}if(rows.items.length)await show();else{$('comparison-result').replaceChildren(node('h2','暂无对照记录'),node('p','按交付说明选择已保留的运行报告，再刷新。查看报告不会发起真实调用。','help'));}}catch(e){$('comparison-notice').textContent=e.message;}}
$('comparison-form').onsubmit=e=>{e.preventDefault();load();};$('comparison-list').onchange=show;load();
