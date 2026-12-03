const $ = id => document.getElementById(id);
const csrf = document.querySelector('meta[name="csrf-token"]').content;

async function api(url, options = {}) {
    const headers = new Headers(options.headers);
    if (options.method && options.method !== 'GET') {
        headers.set('X-CSRF-Token', csrf);
    }
    const response = await fetch(url, { ...options, headers });
    const data = await response.json().catch(() => null);
    if (!response.ok || !data) {
        throw new Error(data?.error || 'Serverfout (HTTP ' + response.status + ').');
    }
    return data;
}

async function run(button, url, options, field, message) {
    const status = $(button + 'Status');
    $(button).disabled = true;
    const start = Date.now();
    status.textContent = message;
    const timer = setInterval(() => {
        status.textContent = message + ' (' + Math.floor((Date.now() - start) / 1000) + ' seconden)';
    }, 1000);
    try {
        const data = await api(url, options);
        $(field).value = data[field];
        status.textContent = 'Verwerking voltooid.';
    } catch (error) {
        status.textContent = 'Fout: ' + error.message;
    } finally {
        clearInterval(timer);
        $(button).disabled = false;
    }
}

function jsonPost(data) {
    return {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(data),
    };
}

$('transcribe').onclick = () => {
    const input = $('audio');
    const [audio] = input.files;
    if (!audio) {
        $('transcribeStatus').textContent = 'Selecteer eerst een bestand.';
        return;
    }
    if (audio.size > Number(input.dataset.maxBytes)) {
        $('transcribeStatus').textContent = 'Kies een bestand van maximaal ' + input.dataset.maxMb + ' MB.';
        return;
    }
    const body = new FormData();
    body.append('audio', audio);
    run('transcribe', '/transcribe', { method: 'POST', body },
        'transcript', 'Whisper verwerkt de opname…');
};

$('summarize').onclick = () => run('summarize', '/summarize', jsonPost({
    transcript: $('transcript').value,
    key: $('key').value,
}), 'summary', 'Gemini analyseert de transcriptie…');

$('download').onclick = () => {
    const file = new Blob([
        'TRANSCRIPTIE\n', $('transcript').value,
        '\n\nAI-ANALYSE\n', $('summary').value,
    ], { type: 'text/plain;charset=utf-8' });
    const link = document.createElement('a');
    link.href = URL.createObjectURL(file);
    link.download = 'vergadering.txt';
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 500);
};

async function refreshHistory() {
    try {
        const meetings = await api('/meetings');
        const list = $('history');
        list.replaceChildren();
        if (!meetings.length) list.textContent = 'Nog geen vergaderingen opgeslagen.';
        for (const meeting of meetings) {
            const row = document.createElement('div');
            const title = document.createElement('strong');
            title.textContent = meeting.title;
            const date = document.createElement('small');
            date.textContent = meeting.created + ' UTC';
            const actions = document.createElement('div');
            actions.className = 'actions';
            const open = document.createElement('button');
            open.textContent = 'Openen';
            open.onclick = async () => {
                try {
                    const data = await api('/meetings/' + meeting.id);
                    $('meetingTitle').value = data.title;
                    $('transcript').value = data.transcript;
                    $('summary').value = data.summary;
                    $('transcript').scrollIntoView({ behavior: 'smooth' });
                    $('saveStatus').textContent = 'Vergadering geopend. Opnieuw opslaan maakt een nieuwe kopie.';
                } catch (error) {
                    $('historyStatus').textContent = error.message;
                }
            };
            const remove = document.createElement('button');
            remove.textContent = 'Verwijderen';
            remove.onclick = async () => {
                if (!confirm('Vergadering verwijderen?')) return;
                try {
                    await api('/meetings/' + meeting.id, { method: 'DELETE' });
                    await refreshHistory();
                } catch (error) {
                    $('historyStatus').textContent = error.message;
                }
            };
            actions.append(open, remove);
            row.append(title, date, actions);
            list.append(row);
        }
        $('historyStatus').textContent = '';
    } catch (error) {
        $('historyStatus').textContent = 'Fout: ' + error.message;
    }
}

$('saveMeeting').onclick = async () => {
    const button = $('saveMeeting');
    button.disabled = true;
    try {
        await api('/meetings', jsonPost({
            title: $('meetingTitle').value,
            transcript: $('transcript').value,
            summary: $('summary').value,
        }));
        $('saveStatus').textContent = 'Vergadering opgeslagen.';
        await refreshHistory();
    } catch (error) {
        $('saveStatus').textContent = 'Fout: ' + error.message;
    } finally {
        button.disabled = false;
    }
};

refreshHistory();
