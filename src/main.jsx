import React, { useEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import './style.css';

const statusLabels = { pending: 'Pending', booked: 'Booked', rejected: 'Rejected', escalated: 'Escalated' };
const urgencyLabels = { emergency: 'Emergency', soon: 'Soon', routine: 'Routine', unknown: 'Unclassified' };

async function request(path, body, method = body ? 'POST' : 'GET') {
  const response = await fetch(path, body ? {
    method,
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  } : { method });
  if (!response.ok) {
    const result = await response.json().catch(() => ({}));
    const error = new Error(typeof result.detail === 'string' ? result.detail : 'The request could not be completed.');
    error.status = response.status;
    throw error;
  }
  return response.json();
}

function ClarificationForm({ item, clarify, busy }) {
  const [copyStatus, setCopyStatus] = useState('');
  const { fields, message } = item.clarification;
  const idPrefix = 'clarification-' + item.id;

  async function copyMessage() {
    try {
      await navigator.clipboard.writeText(message);
      setCopyStatus('Clarification copied.');
    } catch {
      setCopyStatus('Select the message and copy it manually.');
    }
  }

  async function submit(event) {
    event.preventDefault();
    const form = event.currentTarget;
    const answers = Object.fromEntries(
      Array.from(new FormData(form), ([key, value]) => [key, value.trim()]).filter(([, value]) => value),
    );
    if (await clarify(item.id, answers)) form.reset();
  }

  return (
    <details>
      <summary>Request missing details</summary>
      <label htmlFor={idPrefix + '-message'}>Patient clarification message</label>
      <textarea id={idPrefix + '-message'} readOnly value={message} />
      <button type="button" className="secondary" onClick={copyMessage}>Copy clarification</button>
      <p role="status">{copyStatus}</p>
      <form onSubmit={submit} aria-label="Supply missing patient details">
        {fields.map(field => {
          const id = idPrefix + '-' + field.name;
          const type = { date_of_birth: 'date', phone: 'tel' }[field.name] || 'text';
          return (
            <div key={field.name}>
              <label htmlFor={id}>{field.label[0].toUpperCase() + field.label.slice(1)}</label>
              {field.name === 'reason'
                ? <textarea id={id} name={field.name} maxLength={2000} disabled={busy} />
                : <input id={id} name={field.name} type={type} maxLength={field.name === 'phone' ? 32 : 160} disabled={busy} />}
            </div>
          );
        })}
        <button type="submit" disabled={busy}>Save and re-triage</button>
      </form>
    </details>
  );
}

function RequestCard({ item, decide, retry, clarify, busy }) {
  const data = item.details;
  const preference = [
    data.preference_text || data.preferred_date || data.preferred_day,
    data.preferred_time,
  ].filter(Boolean).join(' ');
  const resolvedDate = data.preference_text && (
    data.preferred_week_start ? 'week of ' + data.preferred_week_start : data.preferred_date
  );
  const isEmergency = item.status === 'escalated' || item.urgency === 'emergency' || data.urgency === 'Emergency';
  return (
    <article className={'card ' + item.status}>
      <div className="card-heading">
        <h3>{data.name || 'Unnamed patient'}</h3>
        <div className="badges">
          <span className={'badge ' + item.urgency}>{urgencyLabels[item.urgency]}</span>
          <span className={'badge ' + item.status}>{statusLabels[item.status]}</span>
        </div>
      </div>
      <dl>
        {[
          ['Date of birth', data.date_of_birth],
          ['Phone', data.phone],
          ['Clinician', data.clinician],
          ['Preference', resolvedDate ? preference + ' (' + resolvedDate + ')' : preference],
          ['Reason', data.reason],
        ].map(([label, value]) => (
          <div key={label}><dt>{label}</dt><dd>{value || 'Not provided'}</dd></div>
        ))}
      </dl>
      {item.slot_label && !isEmergency && (
        <p className="slot"><strong>{item.status === 'booked' ? 'Booked appointment' : 'Suggested appointment'}</strong>
          <span>{item.slot_label} · {data.clinician} · {item.slot_id}</span>
        </p>
      )}
      {item.note && <p className="note">{item.note}</p>}
      <details>
        <summary>Original message</summary>
        <p>{item.message}</p>
      </details>
      {item.audit.length > 0 && (
        <details>
          <summary>Audit history</summary>
          <ul>
            {item.audit.map(event => (
              <li key={event.action}>
                {event.action === 'confirm' ? 'Confirmed' : 'Rejected'} by {event.staff_id}{' · '}
                <time dateTime={event.occurred_at}>{event.occurred_at.replace('T', ' ').replace('Z', ' UTC')}</time>
              </li>
            ))}
          </ul>
        </details>
      )}
      {item.clarification && !isEmergency && <ClarificationForm item={item} clarify={clarify} busy={busy} />}
      {item.status === 'pending' && !isEmergency && (
        <div className="actions">
          {item.slot_id && <button disabled={busy || !item.can_confirm} onClick={() => decide(item.id, 'confirm')}>Confirm</button>}
          {item.can_retry && <button disabled={busy} onClick={() => retry(item.id)}>Retry AI triage</button>}
          <button className="secondary" disabled={busy} onClick={() => decide(item.id, 'reject')}>Reject</button>
        </div>
      )}
    </article>
  );
}

function Dashboard({ onSessionExpired }) {
  const [message, setMessage] = useState('');
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [status, setStatus] = useState('');

  async function refresh() {
    try {
      setItems(await request('/api/requests'));
    } catch (error) {
      if (error.status === 401) onSessionExpired();
      else setError(error.message);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => { refresh(); }, []);

  async function run(action) {
    setBusy(true);
    setError('');
    setStatus('');
    try {
      await action();
      return true;
    } catch (error) {
      setError(error.message);
      return false;
    } finally {
      await refresh();
      setBusy(false);
    }
  }

  function submit(event) {
    event.preventDefault();
    run(async () => {
      const item = await request('/api/requests', { message });
      setMessage('');
      setStatus(item.note || 'Appointment suggestion ready for review.');
    });
  }

  function decide(id, decision) {
    run(async () => {
      const item = await request('/api/requests/' + id + '/decision', { decision });
      setStatus(item.note);
    });
  }

  function retry(id) {
    run(async () => {
      const item = await request('/api/requests/' + id + '/retry', {});
      setStatus(item.note || 'Appointment suggestion ready for review.');
    });
  }

  function clarify(id, fields) {
    return run(async () => {
      const item = await request('/api/requests/' + id + '/clarification', fields);
      setStatus(item.note || 'Patient details updated. Review the appointment suggestion.');
    });
  }

  return (
    <main>
        <section className="intake" aria-labelledby="intake-title">
          <h2 id="intake-title">New request</h2>
          <form onSubmit={submit}>
            <label htmlFor="message">Patient message</label>
            <textarea id="message" value={message} maxLength={4000} required
              placeholder="Paste the patient's original message" disabled={busy}
              onChange={event => setMessage(event.target.value)} />
            <button disabled={busy || !message.trim()}>{busy ? 'Working…' : 'Triage request'}</button>
          </form>
        </section>
        <div className="feedback">
          {error && <p role="alert" className="error">{error}</p>}
          {status && <p role="status">{status}</p>}
        </div>
        <section aria-labelledby="queue-title">
          <div className="section-heading">
            <div><h2 id="queue-title">Request dashboard</h2><p>Most urgent requests first</p></div>
            <button className="secondary" disabled={loading || busy} onClick={() => { setError(''); refresh(); }}>Refresh</button>
          </div>
          {loading && <p role="status">Loading requests…</p>}
          {!loading && !error && !items.length && <p className="empty">No requests yet.</p>}
          <div className="queue">{items.map(item => <RequestCard key={item.id} item={item} decide={decide} retry={retry} clarify={clarify} busy={busy} />)}</div>
        </section>
    </main>
  );
}

function App() {
  const [staff, setStaff] = useState(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    request('/api/session')
      .then(result => setStaff(result.staff_id))
      .catch(error => { if (error.status !== 401) setError(error.message); })
      .finally(() => setLoading(false));
  }, []);

  async function signIn(event) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setBusy(true);
    setError('');
    try {
      const result = await request('/api/session', Object.fromEntries(form));
      setStaff(result.staff_id);
    } catch (error) {
      setError(error.message);
    } finally {
      setBusy(false);
    }
  }

  async function signOut() {
    setBusy(true);
    setError('');
    try {
      await request('/api/session', null, 'DELETE');
      setStaff(null);
    } catch (error) {
      if (error.status === 401) setStaff(null);
      else setError(error.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <header>
        <div className="header-inner">
          <div className="mark" aria-hidden="true">+</div><h1>GP appointment triage</h1>
          {staff && <button className="secondary sign-out" disabled={busy} onClick={signOut}>Sign out</button>}
        </div>
      </header>
      {staff ? <Dashboard onSessionExpired={() => setStaff(null)} /> : (
        <main>
          {loading ? <p role="status">Checking staff session…</p> : (
            <section className="intake sign-in" aria-labelledby="sign-in-title">
              <h2 id="sign-in-title">Staff sign in</h2>
              <form onSubmit={signIn}>
                <label htmlFor="username">Username</label>
                <input id="username" name="username" autoComplete="username" required maxLength={80} disabled={busy} />
                <label htmlFor="password">Password</label>
                <input id="password" name="password" type="password" autoComplete="current-password" required maxLength={256} disabled={busy} />
                <button disabled={busy}>Sign in</button>
              </form>
            </section>
          )}
        </main>
      )}
      {error && <div className="feedback global-feedback"><p role="alert" className="error">{error}</p></div>}
    </>
  );
}

createRoot(document.getElementById('root')).render(<App />);

