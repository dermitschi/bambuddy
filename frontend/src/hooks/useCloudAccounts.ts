import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { api } from '../api/client';
import { useAuth } from '../contexts/AuthContext';

/** The account the rest of Bambuddy uses; further ones have their own ids. */
export const MAIN_ACCOUNT = 0;

export interface CloudAccountEntry {
  id: number;
  label: string;
  email: string | null;
  region: string | null;
  signedIn: boolean;
}

/** Every Bambu Cloud account presets can be managed in, the main one first. */
export function useCloudAccounts(): CloudAccountEntry[] {
  const { t } = useTranslation();
  const { hasPermission } = useAuth();
  const { data: status } = useQuery({ queryKey: ['cloudStatus'], queryFn: api.getCloudStatus });
  const { data: further = [] } = useQuery({
    queryKey: ['cloudAccounts'],
    queryFn: api.getCloudAccounts,
    enabled: hasPermission('cloud:auth'),
  });
  return [
    {
      id: MAIN_ACCOUNT,
      label: t('profiles.sync.main'),
      email: status?.email ?? null,
      region: status?.region ?? null,
      signedIn: !!status?.is_authenticated,
    },
    ...further.map(({ id, label, email, region, sign_in_expired }) => ({
      id,
      label,
      email,
      region,
      signedIn: !sign_in_expired,
    })),
  ];
}
