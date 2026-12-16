import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { AlertTriangle, Loader2, Plus, Trash2 } from 'lucide-react';
import { api } from '../api/client';
import type { CloudLoginResponse, CloudPresetCopy } from '../api/client';
import { useToast } from '../contexts/ToastContext';
import type { CloudAccountEntry } from '../hooks/useCloudAccounts';
import { Button } from './Button';
import { ConfirmModal } from './ConfirmModal';

const INPUT =
  'w-full px-3 py-2 bg-bambu-dark border border-bambu-dark-tertiary rounded-lg text-white placeholder-bambu-gray-dark focus:border-bambu-green focus:outline-none';

/** Signs in to a further account, or again to one whose sign-in has expired. */
export function CloudAccountForm({ account, onDone }: { account: CloudAccountEntry | null; onDone: (signedIn: boolean) => void }) {
  const { t } = useTranslation();
  const { showToast } = useToast();
  const queryClient = useQueryClient();
  const [step, setStep] = useState<'email' | 'code' | 'token'>('email');
  const [label, setLabel] = useState(account?.label ?? '');
  const [email, setEmail] = useState(account?.email?.includes('@') ? account.email : '');
  const [password, setPassword] = useState('');
  const [region, setRegion] = useState(account?.region ?? 'global');
  const [code, setCode] = useState('');
  const [token, setToken] = useState('');
  const [tfaKey, setTfaKey] = useState<string | undefined>();
  const [captcha, setCaptcha] = useState(false);

  const submit = useMutation({
    mutationFn: (): Promise<CloudLoginResponse> => {
      if (step === 'token') return api.cloudAccountToken({ label, access_token: token, region });
      if (step === 'code') return api.cloudAccountVerify({ label, email, code, tfa_key: tfaKey, region });
      return api.cloudAccountLogin({ label, email, password, region });
    },
    onSuccess: (result) => {
      setCaptcha(result.reason === 'captcha');
      if (result.success) {
        showToast(t('profiles.login.toast.loggedIn'));
        queryClient.invalidateQueries({ queryKey: ['cloudAccounts'] });
        onDone(true);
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
      className="p-4 mb-6 bg-bambu-dark rounded-lg border border-bambu-dark-tertiary space-y-3 max-w-md"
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
        <Button type="button" variant="secondary" size="sm" onClick={() => onDone(false)}>{t('common.cancel')}</Button>
        <Button type="submit" size="sm" disabled={submit.isPending}>
          {submit.isPending && <Loader2 className="w-4 h-4 animate-spin" />}
          {step === 'code' ? t('profiles.login.verifyButton') : t('profiles.login.loginButton')}
        </Button>
      </div>
    </form>
  );
}

/** Chooses the account whose presets are shown, and adds further ones. */
export function CloudAccountSwitcher({ accounts, selected, onSelect }: {
  accounts: CloudAccountEntry[];
  selected: number;
  onSelect: (accountId: number) => void;
}) {
  const { t } = useTranslation();
  const [adding, setAdding] = useState(false);
  return (
    <>
      <div className="flex flex-wrap items-center gap-2 mb-4">
        {accounts.length > 1 && (
          <div role="group" aria-label={t('profiles.sync.title')} className="flex flex-wrap gap-2">
            {accounts.map((account) => (
              <button
                key={account.id}
                type="button"
                aria-pressed={account.id === selected}
                title={account.email ?? undefined}
                onClick={() => onSelect(account.id)}
                className={`flex items-center gap-2 px-3 py-1.5 text-sm rounded-lg border transition-colors ${
                  account.id === selected
                    ? 'border-bambu-green bg-bambu-green/20 text-white'
                    : 'border-bambu-dark-tertiary bg-bambu-dark text-bambu-gray hover:text-white'
                }`}
              >
                {!account.signedIn && <AlertTriangle className="w-4 h-4 text-yellow-400" />}
                {account.label}
              </button>
            ))}
          </div>
        )}
        <Button variant="secondary" size="sm" onClick={() => setAdding(true)}>
          <Plus className="w-4 h-4" />
          {t('profiles.sync.add')}
        </Button>
      </div>
      {accounts.length > 1 && <p className="text-xs text-bambu-gray mb-4">{t('profiles.sync.hint')}</p>}
      {adding && <CloudAccountForm account={null} onDone={() => setAdding(false)} />}
    </>
  );
}

/** Removes a further account from Bambuddy. */
export function RemoveCloudAccount({ account, onRemoved }: { account: CloudAccountEntry; onRemoved: () => void }) {
  const { t } = useTranslation();
  const { showToast } = useToast();
  const queryClient = useQueryClient();
  const [asking, setAsking] = useState(false);
  const remove = useMutation({
    mutationFn: () => api.removeCloudAccount(account.id),
    onSuccess: () => {
      onRemoved();
      queryClient.invalidateQueries({ queryKey: ['cloudAccounts'] });
    },
    onError: (error: Error) => showToast(error.message, 'error'),
  });
  return (
    <>
      <Button variant="secondary" size="sm" onClick={() => setAsking(true)}>
        <Trash2 className="w-4 h-4" />
        {t('profiles.sync.remove')}
      </Button>
      {asking && (
        <ConfirmModal
          title={`${t('profiles.sync.remove')}: ${account.label}`}
          message={t('profiles.sync.removeWarning')}
          confirmText={t('profiles.sync.remove')}
          variant="danger"
          isLoading={remove.isPending}
          onConfirm={() => remove.mutate()}
          onCancel={() => setAsking(false)}
        />
      )}
    </>
  );
}

/**
 * Which accounts a preset is saved to or deleted from; nothing when there is
 * only one. With `settingId` it says what each other account has by that name.
 */
export function CloudAccountTargets({ accounts, accountId, settingId, action, value, onChange, disabled }: {
  accounts: CloudAccountEntry[];
  /** The account the preset was opened in. */
  accountId: number;
  settingId?: string;
  action: 'save' | 'delete';
  value: number[];
  onChange: (accountIds: number[]) => void;
  disabled?: boolean;
}) {
  const { t } = useTranslation();
  const { data: copies, isFetching, error } = useQuery({
    queryKey: ['cloudSettingCopies', accountId, settingId],
    queryFn: () => api.getCloudSettingCopies(settingId!, accountId),
    enabled: accounts.length > 1 && !!settingId,
    staleTime: 0,
    retry: false,
  });
  if (accounts.length < 2) return null;

  const describe = (copy: CloudPresetCopy) => {
    if (copy.error === 'sign_in_expired') return t('profiles.sync.expired');
    if (copy.error) return copy.error;
    if (!copy.setting_id) return t('profiles.sync.missing');
    return copy.identical ? t('profiles.sync.same') : t('profiles.sync.different');
  };

  return (
    <fieldset className="mb-3" disabled={disabled}>
      <legend className="text-sm text-bambu-gray mb-1">
        {action === 'save' ? t('profiles.sync.saveTo') : t('profiles.sync.deleteFrom')}
      </legend>
      <div className="flex flex-wrap gap-x-6 gap-y-1">
        {accounts.map((account) => {
          const here = account.id === accountId;
          const copy = here ? undefined : copies?.find((entry) => entry.account_id === account.id);
          // Deleting needs the other account's preset; saving makes one where there is none.
          const usable = account.signedIn && !copy?.error && (here || action === 'save' || !!copy?.setting_id);
          return (
            <div key={account.id} className="flex items-center gap-2 text-sm">
              <label className={`flex items-center gap-2 ${usable ? 'text-white' : 'text-bambu-gray'}`}>
                <input
                  type="checkbox"
                  className="accent-bambu-green"
                  checked={value.includes(account.id)}
                  disabled={!usable}
                  onChange={(e) =>
                    onChange(e.target.checked ? [...value, account.id] : value.filter((id) => id !== account.id))
                  }
                />
                {account.label}
              </label>
              {!here && isFetching && <Loader2 className="w-3 h-3 animate-spin text-bambu-gray" />}
              {!copy && !account.signedIn && <span className="text-xs text-yellow-400">{t('profiles.sync.expired')}</span>}
              {copy && (
                <span className={`text-xs ${copy.error || copy.identical === false ? 'text-yellow-400' : 'text-bambu-gray'}`}>
                  {describe(copy)}
                </span>
              )}
            </div>
          );
        })}
      </div>
      {error && <p role="alert" className="text-xs text-red-400 mt-1">{error.message}</p>}
    </fieldset>
  );
}
