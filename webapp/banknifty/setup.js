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
    approve.disabled = !state || (!state.inherit && (!state.enabled || !state.bound)) || !state.profile_enabled ||
      !get('ack').checked || get('server').checked !== state.enabled ||
      get('worker').checked !== state.worker || !document.getElementById('bn-live').checked;
  }
  async function send(action){
    const account = profile.value, seq = ++sequence;
    if (action!=='read' && state?.account!==account) return;
    const payload = {account, action, revision:state?.revision, today:state?.today,
      enabled:get('server').checked, worker:get('worker').checked, ack:get('ack').checked,
      inherit:state?.inherit===true};
    group.disabled = true;
    get('ack').checked = false;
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
      get('shared').textContent=['Zerodha Kite',data.normal?'NORMAL':'LIVE blocked by environment',
        data.index_live?'Index LIVE enabled':'Index LIVE off',
        'Portfolio cap ₹'+Number(data.risk_cap).toLocaleString('en-IN'),'Monthly risk limits apply'].join(' · ');
      get('inherit').hidden=!data.inherit;
      root.querySelector('details').open=!data.inherit && (!data.enabled || !data.bound);
      get('server').checked=data.enabled;
      get('worker').checked=data.worker;
      status.textContent=[account,data.today+' IST',data.profile_enabled?'Profile enabled':'Profile off · save Kite Setup first',
        data.inherit?'Use saved Kite account on approval':(data.bound?'Account bound':'Account unbound')+' · '+(data.enabled?'Server on':'Server off'),
        data.approved?'Approved today':'Daily approval pending',data.managed?'Saved here':'Server defaults'].join(' · ');
      group.disabled=false;
      update();
    }catch{
      if(seq===sequence)status.textContent='Settings unverified. Reload status before retrying.';
    }
  }
  root.querySelectorAll('[data-action]').forEach(b=>b.onclick=()=>send(b.dataset.action));
  root.oninput=update;
  document.getElementById('bn-live').addEventListener('change',update);
  profile.addEventListener('change',()=>send('read'));
  send('read');
});
