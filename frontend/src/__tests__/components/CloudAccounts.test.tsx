/** Managing presets in several Bambu Cloud accounts. */

import { describe, it, expect, beforeEach } from 'vitest';
import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { render } from '../utils';
import { server } from '../mocks/server';
import { ProfilesPage } from '../../pages/ProfilesPage';

const HERS = { id: 7, label: 'P1S', email: 'her@example.com', region: 'global', sign_in_expired: false };
const preset = (setting_id: string, name: string) => ({ setting_id, name, type: 'filament', is_custom: true });

let accounts: (typeof HERS)[];
let lists: Record<string, ReturnType<typeof preset>[]>;
let copy: { setting_id: string | null; identical: boolean | null };
let refuse: string | null;
let sent: string[];
let bodies: Record<string, unknown>[];

beforeEach(() => {
  accounts = [HERS];
  lists = { 0: [preset('PFUSmine', 'eSun PLA')], 7: [preset('PFUShers', 'eSun PLA'), preset('PFUSonly', 'Her PETG')] };
  copy = { setting_id: 'PFUShers', identical: false };
  refuse = null;
  sent = [];
  bodies = [];
  const accountOf = (request: Request) => new URL(request.url).searchParams.get('account') ?? '0';
  const write = async (request: Request, id: string) => {
    const account = accountOf(request);
    if (refuse === account) return HttpResponse.json({ detail: 'refused' }, { status: 502 });
    sent.push(`${request.method} ${account} ${id}`);
    if (request.method !== 'DELETE') bodies.push((await request.json()) as Record<string, unknown>);
    return HttpResponse.json({ success: true, message: '', setting_id: `${id}-new` });
  };
  server.use(
    http.get('*/api/v1/cloud/status', () =>
      HttpResponse.json({ is_authenticated: true, email: 'me@example.com', region: 'global', sign_in_expired: false })),
    http.get('*/api/v1/cloud/accounts', () => HttpResponse.json(accounts)),
    http.get('*/api/v1/cloud/settings', ({ request }) =>
      HttpResponse.json({ filament: lists[accountOf(request)], process: [], printer: [] })),
    http.get('*/api/v1/cloud/base-presets', () => HttpResponse.json({ filament: [], process: [], printer: [] })),
    http.get('*/api/v1/cloud/fields/:type', () => HttpResponse.json({ version: '1', description: '', fields: [] })),
    http.get('*/api/v1/cloud/settings/:id/copies', () =>
      HttpResponse.json([{ account_id: 7, error: null, ...copy }])),
    http.get('*/api/v1/cloud/settings/:id', ({ params }) =>
      HttpResponse.json({
        public: false, type: 'filament', name: 'eSun PLA', base_id: 'GFSA00', setting_id: params.id,
        setting: { filament_flow_ratio: '0.95', filament_settings_id: '"eSun PLA"', updated_time: '1' },
      })),
    http.post('*/api/v1/cloud/settings', ({ request }) => write(request, 'new')),
    http.put('*/api/v1/cloud/settings/:id', ({ request, params }) => write(request, String(params.id))),
    http.delete('*/api/v1/cloud/settings/:id', ({ request, params }) => write(request, String(params.id))),
  );
});

async function openPreset(name = 'eSun PLA') {
  await userEvent.click(await screen.findByText(name));
}

async function edit() {
  await openPreset();
  const button = await screen.findByRole('button', { name: 'Edit' });
  await waitFor(() => expect(button).toBeEnabled());
  await userEvent.click(button);
  return within(await screen.findByRole('group', { name: 'Save to' }));
}

const save = async () => userEvent.click(screen.getByRole('button', { name: 'Save' }));

describe('several cloud accounts', () => {
  it('shows the presets of the chosen account', async () => {
    render(<ProfilesPage />);
    await userEvent.click(await screen.findByRole('button', { name: 'P1S' }));
    expect(await screen.findByText('Her PETG')).toBeInTheDocument();
    expect(screen.getByText('her@example.com')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Main account' }));
    await waitFor(() => expect(screen.queryByText('Her PETG')).not.toBeInTheDocument());
  });

  it('saves only to the account the preset was opened in by default', async () => {
    render(<ProfilesPage />);
    const targets = await edit();
    expect(targets.getByRole('checkbox', { name: 'Main account' })).toBeChecked();
    expect(targets.getByRole('checkbox', { name: 'P1S' })).not.toBeChecked();
    expect(await targets.findByText('has different content')).toBeInTheDocument();
    await save();
    await waitFor(() => expect(sent).toEqual(['PUT 0 PFUSmine']));
    expect(bodies[0]).not.toHaveProperty('base_id');
  });

  it('saves to both, replacing the preset of that name', async () => {
    render(<ProfilesPage />);
    const targets = await edit();
    await userEvent.click(targets.getByRole('checkbox', { name: 'P1S' }));
    await save();
    await waitFor(() => expect(sent).toEqual(['PUT 0 PFUSmine', 'PUT 7 PFUShers']));
    expect(bodies[1]).toMatchObject({ base_id: 'GFSA00', setting: { filament_flow_ratio: '0.95' } });
  });

  it('creates the preset where there is none, leaving the opened one alone', async () => {
    lists[7] = [];
    copy = { setting_id: null, identical: null };
    render(<ProfilesPage />);
    const targets = await edit();
    expect(await targets.findByText('not there yet')).toBeInTheDocument();
    await userEvent.click(targets.getByRole('checkbox', { name: 'P1S' }));
    await userEvent.click(targets.getByRole('checkbox', { name: 'Main account' }));
    await save();
    await waitFor(() => expect(sent).toEqual(['POST 7 new']));
    expect(bodies[0]).toMatchObject({ type: 'filament', name: 'eSun PLA', base_id: 'GFSA00' });
    expect(bodies[0].setting).not.toHaveProperty('updated_time');
  });

  it('stays open with the account that failed', async () => {
    refuse = '7';
    render(<ProfilesPage />);
    const targets = await edit();
    await userEvent.click(targets.getByRole('checkbox', { name: 'P1S' }));
    await save();
    expect(await screen.findByText('P1S: refused')).toBeInTheDocument();
    await waitFor(() => expect(targets.getByRole('checkbox', { name: 'Main account' })).not.toBeChecked());
    expect(targets.getByRole('checkbox', { name: 'P1S' })).toBeChecked();
    refuse = null;
    await save();
    await waitFor(() => expect(sent).toEqual(['PUT 0 PFUSmine', 'PUT 7 PFUShers']));
  });

  it('does not overwrite another preset when renaming', async () => {
    lists[7].push(preset('PFUStaken', 'Taken'));
    render(<ProfilesPage />);
    const targets = await edit();
    await userEvent.click(targets.getByRole('checkbox', { name: 'P1S' }));
    const name = screen.getByDisplayValue('eSun PLA');
    await userEvent.clear(name);
    await userEvent.type(name, 'Taken');
    await save();
    expect(await screen.findByText(/P1S: .*different preset with this name/)).toBeInTheDocument();
    expect(sent).toEqual(['PUT 0 PFUSmine']);
    expect(bodies[0]).toMatchObject({ name: 'Taken', setting: { filament_settings_id: '"Taken"' } });
  });

  it('deletes from the chosen accounts', async () => {
    render(<ProfilesPage />);
    await openPreset();
    await userEvent.click((await screen.findAllByRole('button')).find((b) => b.querySelector('.lucide-trash-2, .lucide-trash2'))!);
    const targets = within(await screen.findByRole('group', { name: 'Delete from' }));
    const hers = targets.getByRole('checkbox', { name: 'P1S' });
    await waitFor(() => expect(hers).toBeEnabled());
    expect(hers).not.toBeChecked();
    await userEvent.click(hers);
    await userEvent.click(screen.getByRole('button', { name: 'Delete' }));
    await waitFor(() => expect(sent).toEqual(['DELETE 0 PFUSmine', 'DELETE 7 PFUShers']));
  });

  it('asks nothing with only one account', async () => {
    accounts = [];
    render(<ProfilesPage />);
    await openPreset();
    const button = await screen.findByRole('button', { name: 'Edit' });
    await waitFor(() => expect(button).toBeEnabled());
    await userEvent.click(button);
    await screen.findByRole('button', { name: 'Save' });
    expect(screen.queryByRole('group', { name: 'Save to' })).not.toBeInTheDocument();
  });
});

describe('signing in to a further account', () => {
  it('adds an account with the e-mailed code', async () => {
    accounts = [];
    const signIns: unknown[] = [];
    server.use(
      http.post('*/api/v1/cloud/accounts/login', async ({ request }) => {
        signIns.push(await request.json());
        return HttpResponse.json({ success: false, needs_verification: true, message: '', verification_type: 'email' });
      }),
      http.post('*/api/v1/cloud/accounts/verify', async ({ request }) => {
        signIns.push(await request.json());
        accounts = [HERS];
        return HttpResponse.json({ success: true, needs_verification: false, message: '' });
      }),
    );
    render(<ProfilesPage />);
    await userEvent.click(await screen.findByRole('button', { name: 'Add account' }));
    await userEvent.type(screen.getByLabelText('Name'), 'P1S');
    await userEvent.type(screen.getByLabelText('Email'), 'her@example.com');
    await userEvent.type(screen.getByLabelText('Password'), 'secret');
    await userEvent.click(screen.getByRole('button', { name: 'Login' }));
    await userEvent.type(await screen.findByLabelText(/6-digit code/), '123456');
    await userEvent.click(screen.getByRole('button', { name: 'Verify' }));
    expect(await screen.findByRole('button', { name: 'P1S' })).toBeInTheDocument();
    expect(signIns).toEqual([
      { label: 'P1S', email: 'her@example.com', password: 'secret', region: 'global' },
      { label: 'P1S', email: 'her@example.com', code: '123456', region: 'global' },
    ]);
  });

  it('asks to sign in again when the sign-in has expired', async () => {
    accounts = [{ ...HERS, sign_in_expired: true }];
    render(<ProfilesPage />);
    await userEvent.click(await screen.findByRole('button', { name: 'P1S' }));
    expect(await screen.findByLabelText('Email')).toHaveValue('her@example.com');
  });
});
