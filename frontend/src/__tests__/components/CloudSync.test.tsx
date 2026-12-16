/** Further cloud accounts, and which presets are copied to them. */

import { describe, it, expect, beforeEach } from 'vitest';
import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { render } from '../utils';
import { server } from '../mocks/server';
import { CloudSyncAccounts, PresetSyncTargets } from '../../components/CloudSync';

const HERS = { id: 7, label: 'P1S', email: 'her@example.com', region: 'global', sign_in_expired: false };
let accounts: (typeof HERS)[];
let sent: { path: string; body: unknown }[];
let putResult: unknown[];

beforeEach(() => {
  accounts = [HERS];
  sent = [];
  putResult = [{ account_id: 7, setting_id: 'PFUS1', synced_at: '2026-12-16T10:00:00', error: null }];
  const record = async (request: Request) => {
    sent.push({ path: new URL(request.url).pathname.replace('/api/v1/cloud/sync', ''), body: await request.json() });
  };
  server.use(
    http.get('*/api/v1/cloud/sync/accounts', () => HttpResponse.json(accounts)),
    http.get('*/api/v1/cloud/sync/presets', () => HttpResponse.json([])),
    http.put('*/api/v1/cloud/sync/presets/:id', async ({ request }) => {
      await record(request);
      return HttpResponse.json(putResult);
    }),
    http.post('*/api/v1/cloud/sync/accounts/login', async ({ request }) => {
      await record(request);
      return HttpResponse.json({ success: false, needs_verification: true, message: '', verification_type: 'email' });
    }),
    http.post('*/api/v1/cloud/sync/accounts/verify', async ({ request }) => {
      await record(request);
      return HttpResponse.json({ success: true, needs_verification: false, message: '' });
    }),
  );
});

describe('PresetSyncTargets', () => {
  it('copies the preset to the ticked account and shows the result', async () => {
    render(<PresetSyncTargets settingId="PFUS1" />);
    const box = await screen.findByRole('checkbox', { name: 'P1S' });
    await waitFor(() => expect(box).toBeEnabled());
    await userEvent.click(box);
    expect(await screen.findByText('Up to date')).toBeInTheDocument();
    expect(sent).toEqual([{ path: '/presets/PFUS1', body: { account_ids: [7] } }]);
    expect(box).toBeChecked();
  });

  it('explains a name conflict', async () => {
    putResult = [{ account_id: 7, setting_id: 'PFUS1', synced_at: null, error: 'name_conflict' }];
    render(<PresetSyncTargets settingId="PFUS1" />);
    const box = await screen.findByRole('checkbox', { name: 'P1S' });
    await waitFor(() => expect(box).toBeEnabled());
    await userEvent.click(box);
    expect(await screen.findByText(/different preset with this name/)).toBeInTheDocument();
  });

  it('shows nothing without a further account', async () => {
    accounts = [];
    render(<PresetSyncTargets settingId="PFUS1" />);
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(screen.queryByText('Copy to further accounts')).not.toBeInTheDocument();
  });
});

describe('CloudSyncAccounts', () => {
  it('adds an account with the e-mailed code', async () => {
    accounts = [];
    render(<CloudSyncAccounts />);
    await userEvent.click(await screen.findByRole('button', { name: 'Add account' }));
    await userEvent.type(screen.getByLabelText('Name'), 'P1S');
    await userEvent.type(screen.getByLabelText('Email'), 'her@example.com');
    await userEvent.type(screen.getByLabelText('Password'), 'secret');
    await userEvent.click(screen.getByRole('button', { name: 'Login' }));
    await userEvent.type(await screen.findByLabelText(/6-digit code/), '123456');
    await userEvent.click(screen.getByRole('button', { name: 'Verify' }));
    await waitFor(() => expect(screen.queryByRole('button', { name: 'Verify' })).not.toBeInTheDocument());
    expect(sent).toEqual([
      { path: '/accounts/login', body: { label: 'P1S', email: 'her@example.com', password: 'secret', region: 'global' } },
      { path: '/accounts/verify', body: { label: 'P1S', email: 'her@example.com', code: '123456', region: 'global' } },
    ]);
  });

  it('offers a new sign-in when one has expired', async () => {
    accounts = [{ ...HERS, sign_in_expired: true }];
    render(<CloudSyncAccounts />);
    await userEvent.click(await screen.findByRole('button', { name: 'Sign in again' }));
    expect(screen.getByLabelText('Email')).toHaveValue('her@example.com');
  });
});
