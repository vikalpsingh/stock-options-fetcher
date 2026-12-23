document.addEventListener('DOMContentLoaded', () => {
  const root = document.getElementById('bn-setup');
  const profile = document.getElementById('kite-profile-select');
  if (!root || !profile) return;
  root.innerHTML = `
    <div class="actions"><strong>Connected Kite profile</strong>
      <button type="button" data-action="read">Reload status</button></div>
    <p role="status"></p><small id="bn-shared"></small>
    <fieldset disabled>
      <p class="status">Uses this profile’s saved Kite session, order permissions, server environment and shared index risk limits. Account identity and NFO / NRML access are verified with Kite.</p>
      <details><summary>Server overrides and background recovery</summary>
      <label><input id="bn-server" type="checkbox"> Enable server execution</label>
      <label><input id="bn-worker" type="checkbox"> Continue approved orders in the background</label>
      <p class="status">Saving clears daily approval. Background recovery can complete authorized orders while this page is closed.</p>
      <button type="button" data-action="save">Save server controls</button></details>
      <p id="bn-inherit" hidden>Approving today will bind the connected account and enable shared server execution for this profile. Each index requires its own LIVE entry switch.</p>
      <h4>Daily approval · IST</h4>
      <p>Daily approval is shared by enabled indices. NIFTY+ SETUP TEST and BANKNIFTY LIVE TEST have separate entry limits.</p>
      <p id="bn-version" hidden>LIVE TEST unavailable. Restart the updated server and refresh Kite Setup.</p>
      <label><input id="bn-test" type="checkbox" autocomplete="off"> BANKNIFTY LIVE TEST · Real money · One iron condor today, one lot only</label>
      <p>Applies when you approve today. Only the standard hedge-first sequence is allowed. A claimed attempt counts even if rejected. Exits stay available. Leaving this unchecked uses normal LIVE rules.</p>
      <label id="bn-separate-label" hidden><input id="bn-separate" type="checkbox" autocomplete="off"> Assess existing positions separately for LIVE TEST. Allow fully covered NIFTY and BANKNIFTY positions without recorded hedge ownership. Their risk still counts. I will keep their hedges in place.</label>
      <label id="bn-test-warning" hidden><input id="bn-test-ack" type="checkbox" autocomplete="off"> I understand this uses real Kite orders and can lose money. I will review and submit manually.</label>
      <label><input id="bn-ack" type="checkbox"> I verified broker permissions, registered IP, events and risk limits for today.</label>
      <div class="actions">
        <button type="button" data-action="approve">Approve today</button>
        <button type="button" data-action="revoke">Revoke approval</button>
      </div>
      <small>Approval expires at midnight IST. Revoking blocks new entries. Check outstanding orders and any filled hedges in Kite.</small>
    </fieldset>`;
  const get = id => root.querySelector('#bn-'+id);
  const status = root.querySelector('[role=status]');
  const group = root.querySelector('fieldset');
  const approve = root.querySelector('[data-action=approve]');
  let state, sequence = 0;
  function update(){
    get('test-warning').hidden=!get('test').checked;
    get('separate-label').hidden=!get('test').checked;
    if(!get('test').checked)get('separate').checked=false;
    if(!get('test').checked)get('test-ack').checked=false;
    approve.disabled = !state || (!state.inherit && (!state.enabled || !state.bound)) || !state.profile_enabled ||
      (get('test').checked&&(!state.bank_enabled||!get('test-ack').checked)) ||
      !get('ack').checked || get('server').checked !== state.enabled ||
      get('worker').checked !== state.worker || document.getElementById('bn-live').checked!==state.bank_enabled ||
      !!document.getElementById('np-live')?.checked!==state.plus_enabled ||
      !!document.getElementById('nifty-condor-test')?.checked!==state.plus_test;
  }
  async function send(action){
    const account = profile.value, seq = ++sequence;
    if (action!=='read' && state?.account!==account) return;
    const payload = {account, action, revision:state?.revision, today:state?.today,
      enabled:get('server').checked, worker:get('worker').checked, ack:get('ack').checked,
      live_test:action==='approve'&&get('test').checked,test_ack:get('test-ack').checked,
      separate_positions:get('test').checked&&get('separate').checked,
      inherit:state?.inherit===true};
    group.disabled = true;
    get('ack').checked = false;
    get('test-ack').checked=false;
    status.textContent = account+' · Checking server settings…';
    try{
      const res = await fetch('/banknifty/setup',{method:'POST',headers:{'X-Bank-Setup':'1'},
        body:new URLSearchParams({payload:JSON.stringify(payload)})});
      const data = await res.json();
      if(seq!==sequence || profile.value!==account)return;
      if(data.error || data.account!==account){
        status.textContent=(data.error || 'Profile changed.')+' Reload status to retry.';
        return;
      }
      state=data;
      get('version').hidden=typeof data.bank_enabled==='boolean';
      get('test').checked=data.live_test===true;
      get('separate').checked=data.separate_positions===true;
      get('separate').disabled=typeof data.separate_positions!=='boolean';
      get('test').disabled=data.bank_enabled!==true;
      get('shared').textContent=['Zerodha Kite',data.normal?'NORMAL':'LIVE blocked by environment',
        data.index_live?'Index LIVE enabled':'Index LIVE off',
        'Portfolio cap ₹'+Number(data.risk_cap).toLocaleString('en-IN'),'Monthly risk limits apply'].join(' · ');
      get('inherit').hidden=!data.inherit;
      root.querySelector('details').open=!data.inherit && (!data.enabled || !data.bound);
      get('server').checked=data.enabled;
      get('worker').checked=data.worker;
      status.textContent=[account,data.today+' IST',data.profile_enabled?'Profile enabled':'Profile off · save Kite Setup first',
        data.inherit?'Use saved Kite account on approval':(data.bound?'Account bound':'Account unbound')+' · '+(data.enabled?'Server on':'Server off'),
        data.approved?'Approved today':'Daily approval pending',data.managed?'Saved here':'Server defaults',
        data.plus_test?'NIFTY+ SETUP TEST enabled':'',data.live_test?'BANKNIFTY LIVE TEST · Real money':''].filter(Boolean).join(' · ');
      group.disabled=false;
      update();
    }catch{
      if(seq===sequence)status.textContent='Settings unverified. Reload status before retrying.';
    }
  }
  root.querySelectorAll('[data-action]').forEach(b=>b.onclick=()=>send(b.dataset.action));
  root.oninput=update;
  document.getElementById('bn-live').addEventListener('change',update);
  for(const id of ['np-live','nifty-condor-test'])document.getElementById(id)?.addEventListener('change',update);
  profile.addEventListener('change',()=>send('read'));
  send('read');
});
