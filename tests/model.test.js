const I18n = require('./i18n.cjs');
const assert = require('node:assert/strict')
const test = require('node:test')
const Model = require('../Model.js')
const Preferences = require('../Preferences.js')
const Prefs = require('../kit/node-loader.cjs').load('FoamyPrefs')
const manifest = require('../manifest.json')
const t=(key,values)=>I18n.text(key,'en',values)
const tNo=(key,values)=>I18n.text(key,'no',values)
const num=(v,d)=>d===undefined?String(v):Number(v).toFixed(d)
const comma=(v,d)=>num(v,d).replace('.',',')
const device=(v={})=>({present:true,isBattery:true,percentage:68,state:1,rate:24.6,capacity:57,timeToFull:2520,timeToEmpty:11520,...v})

test('durations and units follow the language', () => {
  // Units and decimals go through the catalogs and the language's number format.
  assert.equal(Model.duration(2520,t,num),'42 min')
  assert.equal(Model.duration(11520,t,num),'3 h 12 min')
  assert.equal(Model.duration(11520,tNo,num),'3 t 12 min')
  // A few seconds left is still a minute, never "0 min".
  assert.equal(Model.duration(20,t,num),'1 min')
  for (const seconds of [0,0.5,NaN,null,'60']) assert.equal(Model.duration(seconds,t,num),'—',`duration(${seconds})`)
  assert.equal(Model.measurement(null,'%1 W',t,num),'—')
  assert.equal(Model.measurement(NaN,'%1 W',t,num),'—')
  assert.equal(Model.measurement(24.63,'%1 W',t,num),'24.6 W')
  assert.equal(Model.measurement(24.63,'%1 W',tNo,comma),'24,6 W')
  assert.equal(Model.measurement(57,'%1 Wh',t,num),'57 Wh')
  assert.equal(Model.measurement(68,'%1%',tNo,num),'68 %')
})

test('battery state with and without a charge limit', () => {
  for (const charge of [97,98,99,100]) {
    assert.equal(Model.batteryState(device({state:4,percentage:charge}),'ac',100),'charged')
    assert.equal(Model.batteryState(device({state:4,percentage:charge}),'ac',null),'charged')
  }
  // [device overrides, source, charge limit, expected]
  const rows = [
    [{state:4,percentage:80},'ac',80,'holding'],
    [{state:4,percentage:77},'ac',80,'holding'],
    [{state:4,percentage:76},'ac',80,'charged'],
    [{state:4,percentage:80},'battery',80,'discharging'],
    [{state:5},'ac',null,'connected'],
    [{state:5},'ac',80,'holding'],
    [{percentage:80,rate:null,timeToFull:null},'ac',80,'charging'],
    [{percentage:80,rate:0.1},'ac',80,'holding'],
    [{percentage:79,rate:0.2},'ac',80,'holding'],
    [{percentage:79,rate:0.3},'ac',80,'charging'],
    [{percentage:78,rate:0.1},'ac',80,'charging'],
    // A charger that stalls at the limit reports a full time of 8 h or more.
    [{percentage:80,rate:5,timeToFull:28800},'ac',80,'holding'],
    [{percentage:80,rate:5,timeToFull:28799},'ac',80,'charging'],
    [{state:2},'ac',null,'discharging'],
    [{state:0},'ac',null,'connected'],
  ]
  for (const [overrides,source,limit,expected] of rows)
    assert.equal(Model.batteryState(device(overrides),source,limit),expected,`${JSON.stringify(overrides)} on ${source}, limit ${limit}`)
})

test('battery readings are normalized', () => {
  let battery=Model.normalizeBattery(device({state:4,percentage:97}),[{threshold:80,cycles:186},{threshold:100,cycles:45}],'ac')
  assert.equal(battery.threshold,null); assert.equal(battery.cycles,null); assert.equal(battery.state,'charged'); assert.equal(battery.capacity,57); assert.equal(battery.count,2)
  // Two packs with the same limit share it; their cycle counts never add up.
  battery=Model.normalizeBattery(device({state:4,percentage:80}),[{threshold:80,cycles:186},{threshold:80,cycles:45}],'ac')
  assert.equal(battery.threshold,80); assert.equal(battery.cycles,null); assert.equal(battery.count,2); assert.equal(battery.state,'holding')
  battery=Model.normalizeBattery(device(),[{threshold:null,cycles:186}],'ac')
  assert.deepEqual(battery,{present:true,percentage:68,state:'charging',capacity:57,rate:24.6,seconds:2520,cycles:186,threshold:null,count:1})
  assert.equal(Model.normalizeBattery(device(),[{}],'battery').seconds,11520)
  assert.equal(Model.normalizeBattery(device({percentage:150}),[{}],'ac').percentage,null)
  assert.equal(Model.normalizeBattery(device({capacity:0}),[{}],'ac').capacity,null)
  assert.deepEqual(Model.normalizeBattery(null,[],'ac'),{present:false})
  assert.deepEqual(Model.normalizeBattery(device({isBattery:false}),[],'ac'),{present:false})
})

test('a signed discharge rate is a magnitude', () => {
  // changeRate is negative while discharging (Quickshell): shown as a positive wattage, never dropped.
  assert.equal(Model.normalizeBattery(device({state:2,rate:-9.4}),[{}],'battery').rate,9.4)
  assert.equal(Model.normalizeBattery(device({state:2,rate:9.4}),[{}],'battery').rate,9.4)
  for (const rate of [NaN, Infinity, -Infinity, null, undefined, '9.4']) assert.equal(Model.normalizeBattery(device({rate}),[{}],'ac').rate,null)
  assert.equal(Model.batteryState(device({percentage:80,rate:-0.1}),'ac',80),'holding')
  assert.equal(Model.batteryState(device({percentage:80,rate:-5}),'ac',80),'charging')
})

test('sysfs numbers and native paths', () => {
  for (const value of ['', 'x', '-1', '1e3', 'NaN', null, undefined]) assert.equal(Model.sysfsNumber(value),null)
  assert.equal(Model.sysfsNumber('186\n'),186)
  for (const native of ['', '.', '..', '../../etc', 'a/b']) assert.equal(Model.safeNative(native),'')
  assert.equal(Model.safeNative('BAT0'),'BAT0')
})

test('busctl profile replies', () => {
  // Profiles from busctl (the daemon), never powerprofilesctl.
  const line=(type,data)=>JSON.stringify({type,data})
  const list=names=>line('aa{sv}',names.map(p=>({Profile:{type:'s',data:p}})))
  const reply=`${line('s','performance')}\n${list(['power-saver','balanced','performance'])}\n`
  assert.deepEqual(Model.parseProfiles(reply),{profiles:['power-saver','balanced','performance'],active:'performance'})
  // Known names only, in the widget's order, whatever order the daemon sends.
  assert.deepEqual(Model.parseProfiles(`${line('s','balanced')}\n${list(['performance','turbo','balanced'])}`),{profiles:['balanced','performance'],active:'balanced'})
  for (const bad of [
    '',
    '{}',
    'x\ny',
    `${line('s','turbo')}\n${list([])}`,
    `${line('s','performance')}\n${list(['balanced'])}`,
    `${line('s',1)}\n${list(['balanced'])}`,
    line('s','balanced'),
    reply + '{}',
    `${line('b','balanced')}\n${list(['balanced'])}`,
    `${line('s','balanced')}\n${line('as',[{Profile:{type:'s',data:'balanced'}}])}`,
    ...[{type:'s',data:12},{type:'b',data:'turbo'},{data:'turbo'}].map(
      profile=>`${line('s','balanced')}\n${line('aa{sv}',[{Profile:{type:'s',data:'balanced'}},{Profile:profile}])}`),
    // One entry without a profile name spoils the reply, as for the helper:
    // the popup must not offer profiles that every action then refuses.
    ...[{},{Driver:{type:'s',data:'x'}},{Profile:{type:'s'}},{Profile:'balanced'},null,'balanced'].map(
      entry=>`${line('s','balanced')}\n${line('aa{sv}',[{Profile:{type:'s',data:'balanced'}},entry])}`),
  ]) assert.throws(()=>Model.parseProfiles(bad),undefined,JSON.stringify(bad))
  assert.deepEqual(Model.availableProfiles(false),['power-saver','balanced'])
})

test('effective defaults follow omarchy-powerprofiles-set', () => {
  // tests/integration.py checks the two no-file values against the real script.
  assert.equal(Model.effectiveDefault('','ac',Model.PROFILES),'performance')
  assert.equal(Model.effectiveDefault('','battery',Model.PROFILES),'balanced')
  assert.equal(Model.effectiveDefault('performance\n','ac',['power-saver','balanced']),'balanced')
  assert.equal(Model.effectiveDefault('power-saver\n','battery',Model.PROFILES),'power-saver')
})

test('header icon follows the battery state', () => {
  // FoamyIcon battery set.
  assert.equal(Model.headerIcon(null), 'battery')
  assert.equal(Model.headerIcon({present:true,state:'charging',percentage:41}), 'battery-charging')
  assert.equal(Model.headerIcon({present:true,state:'discharging',percentage:8}), 'battery-warning')
  assert.equal(Model.headerIcon({present:true,state:'connected',percentage:8}), 'battery-low')
  assert.equal(Model.headerIcon({present:true,state:'discharging',percentage:50}), 'battery-medium')
  assert.equal(Model.headerIcon({present:true,state:'holding',percentage:80}), 'battery-full')
})

const bar=(settings,fraction,discharging)=>Preferences.showBarPercentage(Prefs.values(Preferences.fields,settings),fraction,discharging)

test('bar percentage: main switch and low-only mode', () => {
  const fractions=[0,0.1,0.104,0.105,0.5,1]
  // The main switch gates both modes; the low-only choice is kept while it is off.
  for (const showPercentageWhenLow of [false,true])
    for (const fraction of [...fractions,null])
      for (const discharging of [false,true])
        assert.equal(bar({showPercentage:false,showPercentageWhenLow},fraction,discharging),false,`off, low-only ${showPercentageWhenLow}, ${fraction}, discharging ${discharging}`)
  for (const fraction of [0,0.5,1,null])
    for (const discharging of [false,true])
      assert.equal(bar({showPercentage:true,showPercentageWhenLow:false},fraction,discharging),true,`on, ${fraction}, discharging ${discharging}`)
  // Low-only: at most 10% (rounded) while discharging, as Omarchy's warning.
  const low={showPercentage:true,showPercentageWhenLow:true}
  for (const fraction of [0,0.1,0.104]) assert.equal(bar(low,fraction,true),true,`low-only, ${fraction}, discharging`)
  for (const fraction of [0.105,0.5,1]) assert.equal(bar(low,fraction,true),false,`low-only, ${fraction}, discharging`)
  for (const fraction of fractions) assert.equal(bar(low,fraction,false),false,`low-only, ${fraction}, not discharging`)
})

test('invalid levels and invalid stored values', () => {
  for (const fraction of [null,undefined,NaN,Infinity,-0.1,1.1,'0.1']) {
    assert.equal(bar({showPercentage:true,showPercentageWhenLow:true},fraction,true),false)
  }
  assert.equal(bar({showPercentageWhenLow:'true'},0.05,true),false)
  assert.equal(bar({showPercentage:'true'},0.5,true),false)
  assert.equal(bar({showPercentage:true,showPercentageWhenLow:'true'},0.5,true),true)
})

test('manifest agrees with the preference schema and names the stock panel', () => {
  const shape=fields=>fields.map(f=>[f.key,f.type,f.defaultValue])
  assert.deepEqual(shape(manifest.barWidget.schema),shape(Preferences.fields))
  assert.deepEqual(manifest.barWidget.defaults,Object.fromEntries(Preferences.fields.map(f=>[f.key,f.defaultValue])))
  // Omarchy routes the stock Super+Ctrl+P binding (panel = "omarchy.power")
  // to an enabled plugin that names the stock panel here.
  assert.equal(manifest.omarchy?.clonedFrom,'omarchy.power')
})

test('bar glyphs: 10 levels, a charging set, one plug glyph', () => {
  const levels = ['󰁺','󰁻','󰁼','󰁽','󰁾','󰁿','󰂀','󰂁','󰂂','󰁹']
  const charging = ['󰢜','󰂆','󰂇','󰂈','󰢝','󰂉','󰢞','󰂊','󰂋','󰂅']
  for (let i=0;i<10;i++) {
    for (const percentage of [i*10,i*10+9.99]) {
      assert.equal(Model.batteryIcon(percentage,'discharging'),levels[i])
      assert.equal(Model.batteryIcon(percentage,'charging'),charging[i])
    }
  }
  assert.equal(Model.batteryIcon(100,'charging'),charging[9])
  assert.equal(Model.batteryIcon(100,'discharging'),levels[9])
  for (const state of ['charged','holding','connected']) assert.equal(Model.batteryIcon(80,state),'󱟢')
  assert.equal(Model.batteryIcon(null,'discharging'),levels[0])
})
