// Executa o mesmo validador exportado, sem rede ou modelo.
const fs = require('node:fs');
const assert = require('node:assert/strict');
const test = require('node:test');
const workflow = JSON.parse(fs.readFileSync('workflows/02-document-processing.json', 'utf8'));
const code = workflow.nodes.find(n => n.name === 'Validar resposta').parameters.jsCode;
const validate = new Function('$json', '$', code);
const items = [{sku:'KIT', quantity:2, unit_cents:25000}];
const source = () => ({first:()=>({json:{supplier_code:'S1',expected_items:items}})});
const sample = {supplier_reference:'S1',items,category:'outros',missing_fields:[],risk_flags:[]};

function check(response) {
  return validate({done:true,response},source)[0].json.result;
}

test('JSON malformado, campos ausentes, excesso e tipos inválidos exigem revisão', () => {
  for (const raw of ['{','null','[]',' '.repeat(4097), '{}',
      JSON.stringify({...sample,category:'aprovar'}),
      JSON.stringify({...sample,items:[{...items[0],quantity:'2'}]}),
      JSON.stringify({...sample,approve:true})]) {
    assert.equal(check(raw),'INVALID_OUTPUT');
  }
});
test('Divergências e sinais de risco impedem correspondência', () => {
  for (const change of [{supplier_reference:'S2'}, {risk_flags:['risco']},
      {missing_fields:['quantidade']}, {items:[{...items[0],unit_cents:1}]}]) {
    assert.equal(check(JSON.stringify({...sample,...change})),'REVIEW');
  }
});
test('Indisponibilidade e resposta consistente têm resultados distintos', () => {
  assert.equal(validate({error:'timeout'},source)[0].json.result,'UNAVAILABLE');
  assert.equal(check(JSON.stringify(sample)),'MATCH');
});
