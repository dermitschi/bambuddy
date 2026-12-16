import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { AlertTriangle, Check, Loader2, Plus, RefreshCw, Trash2, Users } from 'lucide-react';
import { api } from '../api/client';
import type { CloudLoginResponse, CloudPresetSync, CloudSyncAccount } from '../api/client';
import { useToast } from '../contexts/ToastContext';
import { Button } from './Button';
import { ConfirmModal } from './ConfirmModal';

const ACCOUNTS_KEY = ['cloudSyncAccounts'];
const SYNCS_KEY = ['cloudPresetSyncs'];
const INPUT =
  'w-full px-3 py-2 bg-bambu-dark border border-bambu-dark-tertiary rounded-lg text-white placeholder-bambu-gray-dark focus:border-bambu-green focus:outline-none';

function useSyncResult() {
  const queryClient = useQueryClient();
  const { showToast } = useToast();
  return {
    onSuccess: (rows: CloudPresetSync[]) => {
      queryClient.setQueryData(SYNCS_KEY, rows);
      // A sync is what finds out that a sign-in has expired.
      queryClient.invalidateQueries({ queryKey: ACCOUNTS_KEY });
    },
    onError: (error: Error) => showToast(error.message, 'error'),
  };
}

function AccountForm({ account, onDone }: { account: CloudSyncAccount | null; onDone: () => void }) {
  const { t } = useTranslation();
  const { showToast } = useToast();
  const [step, setStep] = useState<'email' | 'code' | 'token'>('email');
  const [label, setLabel] = useState(account?.label ?? '');
  const [email, setEmail] = useState(account?.email.includes('@') ? account.email : '');
  const [password, setPassword] = useState('');
  const [region, setRegion] = useState(account?.region ?? 'global');
  const [code, setCode] = useState('');
  const [token, setToken] = useState('');
  const [tfaKey, setTfaKey] = useState<string | undefined>();
  const [captcha, setCaptcha] = useState(false);

  const submit = useMutation({
    mutationFn: (): Promise<CloudLoginResponse> => {
      if (step === 'token') return api.cloudSyncToken({ label, access_token: token, region });
      if (step === 'code') return api.cloudSyncVerify({ label, email, code, tfa_key: tfaKey, region });
      return api.cloudSyncLogin({ label, email, password, region });
    },
    onSuccess: (result) => {
      setCaptcha(result.reason === 'captcha');
      if (result.success) {
        showToast(t('profiles.login.toast.loggedIn'));
        onDone();
      } else if (result.needs_verification) {
        setTfaKey(result.tfa_key ?? undefined);
        setStep('code');
      } else if (result.reason !== 'captcha') {
        showToast(result.message, 'error');
      }
    },
    onError: (error: Error) => showToast(error.message, 'error'),
  });

  return (
    <form
      className="mt-3 pt-3 border-t border-bambu-dark-tertiary space-y-3 max-w-md"
      onSubmit={(e) => {
        e.preventDefault();
        submit.mutate();
      }}
    >
      {captcha && step !== 'token' && <p role="alert" className="text-xs text-amber-400">{t('profiles.login.captchaBody')}</p>}
      {step === 'code' ? (
        <label className="block text-sm text-bambu-gray">
          {tfaKey ? t('profiles.login.enterTotpHint') : t('profiles.login.checkEmail', { email })}
          <input
            className={`${INPUT} mt-1`}
            inputMode="numeric"
            autoComplete="one-time-code"
            value={code}
            onChange={(e) => setCode(e.target.value.replace(/\D/g, '').slice(0, 6))}
            required
          />
        </label>
      ) : (
        <>
          <label className="block text-sm text-bambu-gray">
            {t('profiles.sync.name')}
            <input className={`${INPUT} mt-1`} value={label} maxLength={100} onChange={(e) => setLabel(e.target.value)} required />
          </label>
          {step === 'token' ? (
            <label className="block text-sm text-bambu-gray">
              {t('profiles.login.accessToken')}
              <textarea className={`${INPUT} mt-1 text-xs font-mono`} rows={3} value={token} onChange={(e) => setToken(e.target.value)} required />
            </label>
          ) : (
            <>
              <label className="block text-sm text-bambu-gray">
                {t('profiles.login.email')}
                <input className={`${INPUT} mt-1`} type="email" autoComplete="off" value={email} onChange={(e) => setEmail(e.target.value)} required />
              </label>
              <label className="block text-sm text-bambu-gray">
                {t('profiles.login.password')}
                <input className={`${INPUT} mt-1`} type="password" autoComplete="new-password" value={password} onChange={(e) => setPassword(e.target.value)} required />
              </label>
            </>
          )}
          <label className="block text-sm text-bambu-gray">
            {t('profiles.login.region')}
            <select className={`${INPUT} mt-1`} value={region} onChange={(e) => setRegion(e.target.value)}>
              <option value="global">{t('profiles.login.regionGlobal')}</option>
              <option value="china">{t('profiles.login.regionChina')}</option>
            </select>
          </label>
          <button
            type="button"
            className="text-xs text-bambu-green hover:underline"
            onClick={() => setStep(step === 'token' ? 'email' : 'token')}
          >
            {step === 'token' ? t('profiles.login.useEmail') : t('profiles.login.useToken')}
          </button>
        </>
      )}
      <div className="flex gap-2">
        <Button type="button" variant="secondary" size="sm" onClick={onDone}>{t('common.cancel')}</Button>
        <Button type="submit" size="sm" disabled={submit.isPending}>
          {submit.isPending && <Loader2 className="w-4 h-4 animate-spin" />}
          {step === 'code' ? t('profiles.login.verifyButton') : t('profiles.login.loginButton')}
        </Button>
      </div>
    </form>
  );
}

/** The accounts presets can be copied to, on the Bambu Cloud tab. */
export function CloudSyncAccounts() {
  const { t } = useTranslation();
  const { showToast } = useToast();
  const queryClient = useQueryClient();
  const [form, setForm] = useState<{ account: CloudSyncAccount | null } | null>(null);
  const [removing, setRemoving] = useState<CloudSyncAccount | null>(null);
  const { data: accounts = [] } = useQuery({ queryKey: ACCOUNTS_KEY, queryFn: api.getCloudSyncAccounts });
  const result = useSyncResult();

  const run = useMutation({
    mutationFn: api.runCloudPresetSync,
    onError: result.onError,
    onSuccess: (rows) => {
      result.onSuccess(rows);
      const failed = rows.find((row) => row.error);
      if (!failed) showToast(t('profiles.sync.synced'));
      else if (failed.error === 'name_conflict') showToast(t('profiles.sync.conflict'), 'error');
      else if (failed.error === 'sign_in_expired') showToast(t('profiles.sync.expired'), 'error');
      else showToast(t('profiles.sync.failed', { error: failed.error }), 'error');
    },
  });
  const remove = useMutation({
    mutationFn: (id: number) => api.removeCloudSyncAccount(id),
    onSuccess: () => {
      setRemoving(null);
      queryClient.invalidateQueries({ queryKey: ACCOUNTS_KEY });
      queryClient.invalidateQueries({ queryKey: SYNCS_KEY });
    },
    onError: result.onError,
  });

  return (
    <div className="p-3 mb-6 bg-bambu-dark rounded-lg border border-bambu-dark-tertiary">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="min-w-0">
          <h2 className="text-sm font-medium text-white flex items-center gap-2">
            <Users className="w-4 h-4 text-bambu-green" />
            {t('profiles.sync.title')}
          </h2>
          <p className="text-xs text-bambu-gray mt-1">{t('profiles.sync.hint')}</p>
        </div>
        <div className="flex gap-2">
          {accounts.length > 0 && (
            <Button variant="secondary" size="sm" onClick={() => run.mutate()} disabled={run.isPending}>
              <RefreshCw className={`w-4 h-4 ${run.isPending ? 'animate-spin' : ''}`} />
              {t('profiles.sync.syncNow')}
            </Button>
          )}
          <Button variant="secondary" size="sm" onClick={() => setForm({ account: null })}>
            <Plus className="w-4 h-4" />
            {t('profiles.sync.add')}
          </Button>
        </div>
      </div>
      {accounts.map((account) => (
        <div key={account.id} className="flex flex-wrap items-center gap-2 mt-2 text-sm">
          <span className="text-white">{account.label}</span>
          {account.email !== account.label && <span className="text-bambu-gray">{account.email}</span>}
          {account.sign_in_expired && (
            <>
              <span className="text-yellow-400 flex items-center gap-1">
                <AlertTriangle className="w-4 h-4" />
                {t('profiles.sync.expired')}
              </span>
              <button type="button" className="text-bambu-green hover:underline" onClick={() => setForm({ account })}>
                {t('profiles.sync.signInAgain')}
              </button>
            </>
          )}
          <button
            type="button"
            className="ml-auto p-1 text-bambu-gray hover:text-red-400"
            aria-label={`${t('profiles.sync.remove')}: ${account.label}`}
            title={t('profiles.sync.remove')}
            onClick={() => setRemoving(account)}
          >
            <Trash2 className="w-4 h-4" />
          </button>
        </div>
      ))}
      {form && (
        <AccountForm
          key={form.account?.id ?? 'new'}
          account={form.account}
          onDone={() => {
            setForm(null);
            queryClient.invalidateQueries({ queryKey: ACCOUNTS_KEY });
          }}
        />
      )}
      {removing && (
        <ConfirmModal
          title={`${t('profiles.sync.remove')}: ${removing.label}`}
          message={t('profiles.sync.removeWarning')}
          confirmText={t('profiles.sync.remove')}
          variant="danger"
          isLoading={remove.isPending}
          onConfirm={() => remove.mutate(removing.id)}
          onCancel={() => setRemoving(null)}
        />
      )}
    </div>
  );
}

/** Which accounts one preset is copied to, in its detail dialog. */
export function PresetSyncTargets({ settingId }: { settingId: string }) {
  const { t } = useTranslation();
  const { data: accounts = [] } = useQuery({ queryKey: ACCOUNTS_KEY, queryFn: api.getCloudSyncAccounts });
  const { data: syncs = [], isSuccess } = useQuery({ queryKey: SYNCS_KEY, queryFn: api.getCloudPresetSyncs });
  const save = useMutation({
    mutationFn: (accountIds: number[]) => api.setCloudPresetTargets(settingId, accountIds),
    ...useSyncResult(),
  });
  if (accounts.length === 0) return null;

  const rows = new Map(syncs.filter((row) => row.setting_id === settingId).map((row) => [row.account_id, row]));
  const toggle = (id: number) =>
    save.mutate(rows.has(id) ? [...rows.keys()].filter((other) => other !== id) : [...rows.keys(), id]);
  const problem = (row: CloudPresetSync) => {
    if (row.error === 'name_conflict') return t('profiles.sync.conflict');
    if (row.error === 'sign_in_expired') return t('profiles.sync.expired');
    return t('profiles.sync.failed', { error: row.error });
  };

  return (
    <div className="flex-shrink-0 p-4 border-t border-bambu-dark-tertiary">
      <h3 className="text-sm font-medium text-white">{t('profiles.sync.copyTo')}</h3>
      <p className="text-xs text-bambu-gray mb-2">{t('profiles.sync.copyToHint')}</p>
      {accounts.map((account) => {
        const row = rows.get(account.id);
        return (
          <div key={account.id} className="flex flex-wrap items-center gap-x-3 text-sm">
            <label className="flex items-center gap-2 text-white">
              <input
                type="checkbox"
                className="accent-bambu-green"
                checked={!!row}
                disabled={!isSuccess || save.isPending}
                onChange={() => toggle(account.id)}
              />
              {account.label}
            </label>
            {save.isPending && <Loader2 className="w-4 h-4 animate-spin text-bambu-gray" />}
            {row?.error && <span className="text-red-400">{problem(row)}</span>}
            {row && !row.error && row.synced_at && (
              <span className="text-bambu-green flex items-center gap-1">
                <Check className="w-4 h-4" />
                {t('profiles.sync.copied')}
              </span>
            )}
          </div>
        );
      })}
    </div>
  );
}
