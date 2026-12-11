import React, { useEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import './style.css';

const statusLabels = { pending: 'Pending', booked: 'Booked', rejected: 'Rejected', escalated: 'Escalated' };
const urgencyLabels = { emergency: 'Emergency', soon: 'Soon', routine: 'Routine', unknown: 'Unclassified' };

async function request(path, body) {
  const response = await fetch(path, body ? {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  } : undefined);
  if (!response.ok) {
    const result = await response.json().catch(() => ({}));
    throw new Error(typeof result.detail === 'string' ? result.detail : 'The request could not be completed.');
  }
  return response.json();
}

function RequestCard({ item, decide, busy }) {
  const data = item.details;
  const preference = [data.preferred_date || data.preferred_day, data.preferred_time].filter(Boolean).join(' ');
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
          ['Preference', preference],
          ['Reason', data.reason],
        ].map(([label, value]) => (
          <div key={label}><dt>{label}</dt><dd>{value || 'Not provided'}</dd></div>
        ))}
      </dl>
      {item.slot_label && (
        <p className="slot"><strong>{item.status === 'booked' ? 'Booked appointment' : 'Suggested appointment'}</strong>
          <span>{item.slot_label} · {data.clinician} · {item.slot_id}</span>
        </p>
      )}
      {item.note && <p className="note">{item.note}</p>}
      <details>
        <summary>Original message</summary>
        <p>{item.message}</p>
      </details>
      {item.status === 'pending' && (
        <div className="actions">
          {item.slot_id && <button disabled={busy} onClick={() => decide(item.id, 'confirm')}>Confirm</button>}
          <button className="secondary" disabled={busy} onClick={() => decide(item.id, 'reject')}>Reject</button>
        </div>
      )}
    </article>
  );
}

function App() {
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
      setError(error.message);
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
    } catch (error) {
      setError(error.message);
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

  return (
    <>
      <header><div className="header-inner"><div className="mark" aria-hidden="true">+</div><h1>GP appointment triage</h1></div></header>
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
          <div className="queue">{items.map(item => <RequestCard key={item.id} item={item} decide={decide} busy={busy} />)}</div>
        </section>
      </main>
    </>
  );
}

createRoot(document.getElementById('root')).render(<App />);

