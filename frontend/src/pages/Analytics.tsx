import { Badge, Button, Group, Paper, SegmentedControl, Select, SimpleGrid, Stack, Switch, Table, Text, TextInput, Title, Tooltip } from '@mantine/core';
import { IconDownload } from '@tabler/icons-react';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { useState } from 'react';

import { api, qs, type Campaign } from '../api';
import { useAuth } from '../auth';
import { FunnelChart, LineChart, type Series } from '../components/Charts';
import { notifyError, useVacancies, vacancyLabel } from '../hooks';
import { todayKey } from '../labels';

type Funnel = Record<'sent' | 'delivered' | 'read' | 'replied' | 'fit' | 'booked' | 'attended', number> & {
  conv: Record<string, number | null>; step: Record<string, number | null>;
};
interface Summary {
  period: { from: string; to: string };
  funnel: Funnel;
  campaigns: (Funnel & { id: number; name: string; vacancy: string | null; status: string })[];
  vacancies: { id: number; vacancy: string; candidates: number; replied: number; fit: number; booked: number; attended: number; no_show: number;
    offer: number; hired: number; conv: Record<string, number | null>; attendance_rate: number | null }[];
  recruiters: { id: number; name: string; dialogs: number; waiting_now: number; messages: number; median_response_min: number | null;
    booked: number; attended: number; no_show: number; attendance_rate: number | null; offer: number; hired: number }[];
  daily: { date: string; sent: number; replied: number; booked: number; attended: number; inbound: number }[];
  totals: { candidates_new: number; unsubscribed: number };
  labels: Record<string, string>;
}

const STEPS = ['sent', 'delivered', 'read', 'replied', 'fit', 'booked', 'attended'] as const;
const SERIES: Series[] = [
  { key: 'sent', label: 'Отправлено', color: 'var(--viz-s1)' },
  { key: 'replied', label: 'Ответили', color: 'var(--viz-s2)' },
  { key: 'booked', label: 'Записаны', color: 'var(--viz-s3)' },
  { key: 'attended', label: 'Пришли', color: 'var(--viz-s4)' },
];

function shift(days: number): string {
  return new Date(Date.now() - days * 86400000).toLocaleDateString('sv-SE', { timeZone: 'Asia/Almaty' });
}
const p = (v: number | null | undefined) => (v == null ? '—' : `${v}%`);

export default function AnalyticsPage() {
  const { can } = useAuth();
  const vacancies = useVacancies();
  const campaigns = useQuery({ queryKey: ['campaigns'], queryFn: () => api<Campaign[]>('/campaigns') });
  const [preset, setPreset] = useState('30');
  const [range, setRange] = useState({ from: shift(29), to: todayKey() });
  const [vacancy, setVacancy] = useState<string | null>(null);
  const [campaign, setCampaign] = useState<string | null>(null);
  const [table, setTable] = useState(false);
  const params = { date_from: range.from, date_to: range.to, vacancy_id: vacancy, campaign_id: campaign };
  const q = useQuery({ queryKey: ['analytics', params], queryFn: () => api<Summary>(`/analytics/summary${qs(params)}`), placeholderData: keepPreviousData });

  const setP = (v: string) => {
    setPreset(v);
    if (v === 'month') setRange({ from: todayKey().slice(0, 8) + '01', to: todayKey() });
    else if (v !== 'custom') setRange({ from: shift(Number(v) - 1), to: todayKey() });
  };
  const exportXlsx = async () => {
    try {
      const res = await fetch(`/api/analytics/export.xlsx${qs(params)}`, { credentials: 'same-origin' });
      if (!res.ok) throw new Error(`Ошибка ${res.status}`);
      const url = URL.createObjectURL(await res.blob());
      const a = document.createElement('a');
      a.href = url;
      a.download = `Аналитика ${range.from} — ${range.to}.xlsx`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (e) { notifyError(e); }
  };

  const d = q.data;
  const f = d?.funnel;
  return (
    <Stack style={{ opacity: q.isFetching && d ? 0.6 : 1, transition: 'opacity .15s' }}>
      <Group justify="space-between">
        <Title order={2}>Аналитика</Title>
        {can('admin', 'lead') && <Button variant="default" leftSection={<IconDownload size={16} />} onClick={exportXlsx}>Выгрузить в Excel</Button>}
      </Group>

      <Group align="flex-end" gap="xs">
        <SegmentedControl value={preset} onChange={setP} data={[{ value: '7', label: '7 дней' }, { value: '30', label: '30 дней' },
          { value: '90', label: '90 дней' }, { value: 'month', label: 'С начала месяца' }, { value: 'custom', label: 'Период' }]} />
        {preset === 'custom' && (
          <>
            <TextInput type="date" size="sm" value={range.from} max={range.to} onChange={(e) => setRange({ ...range, from: e.currentTarget.value })} />
            <TextInput type="date" size="sm" value={range.to} min={range.from} max={todayKey()} onChange={(e) => setRange({ ...range, to: e.currentTarget.value })} />
          </>
        )}
        <Select placeholder="Все вакансии" clearable searchable value={vacancy} onChange={setVacancy} w={240}
          data={(vacancies.data ?? []).map((v) => ({ value: String(v.id), label: vacancyLabel(v) }))} />
        <Select placeholder="Все рассылки" clearable searchable value={campaign} onChange={setCampaign} w={240}
          data={(campaigns.data ?? []).filter((c) => c.status !== 'draft').map((c) => ({ value: String(c.id), label: c.name }))} />
      </Group>

      {f && d && (
        <>
          <SimpleGrid cols={{ base: 2, sm: 3, lg: 6 }}>
            <Tile label="Отправлено" value={f.sent} />
            <Tile label="Ответили" value={f.replied} sub={p(f.conv.replied)} />
            <Tile label="Прошли скрининг" value={f.fit} sub={p(f.conv.fit)} />
            <Tile label="Записаны" value={f.booked} sub={p(f.conv.booked)} />
            <Tile label="Пришли" value={f.attended} sub={p(f.conv.attended)} />
            <Tile label="Новых кандидатов" value={d.totals.candidates_new} sub={d.totals.unsubscribed ? `отписались: ${d.totals.unsubscribed}` : undefined} />
          </SimpleGrid>

          <SimpleGrid cols={{ base: 1, lg: 2 }}>
            <Paper withBorder p="md">
              <Text fw={600}>Воронка рассылок</Text>
              <Text size="xs" c="dimmed" mb="sm">Кандидаты, которым первое сообщение ушло в выбранный период. Процент — от отправленных</Text>
              {f.sent ? (
                <FunnelChart steps={STEPS.map((k, i) => ({ key: k, label: d.labels[k], value: f[k], ofTotal: i ? f.conv[k] : null, ofPrev: i ? f.step[k] : null }))} />
              ) : <Text c="dimmed" size="sm" py="xl" ta="center">За период рассылок не было</Text>}
            </Paper>
            <Paper withBorder p="md">
              <Group justify="space-between">
                <Text fw={600}>По дням</Text>
                <Switch size="xs" label="Таблица" checked={table} onChange={(e) => setTable(e.currentTarget.checked)} />
              </Group>
              <Text size="xs" c="dimmed" mb="sm">Отправки, ответы, записи и приходы по дате события</Text>
              {table ? (
                <Table fz="xs" striped>
                  <Table.Thead><Table.Tr><Table.Th>Дата</Table.Th>{SERIES.map((s) => <Table.Th key={s.key} ta="right">{s.label}</Table.Th>)}<Table.Th ta="right">Входящих</Table.Th></Table.Tr></Table.Thead>
                  <Table.Tbody>
                    {[...d.daily].reverse().map((r) => (
                      <Table.Tr key={r.date}><Table.Td>{new Date(r.date).toLocaleDateString('ru-RU')}</Table.Td>
                        <Table.Td ta="right">{r.sent}</Table.Td><Table.Td ta="right">{r.replied}</Table.Td><Table.Td ta="right">{r.booked}</Table.Td>
                        <Table.Td ta="right">{r.attended}</Table.Td><Table.Td ta="right">{r.inbound}</Table.Td></Table.Tr>
                    ))}
                  </Table.Tbody>
                </Table>
              ) : <LineChart data={d.daily} series={SERIES} xKey="date" />}
            </Paper>
          </SimpleGrid>

          {d.campaigns.length > 0 && (
            <Paper withBorder p="md" style={{ overflowX: 'auto' }}>
              <Text fw={600} mb="sm">По рассылкам</Text>
              <Table fz="sm" miw={900} highlightOnHover>
                <Table.Thead><Table.Tr><Table.Th>Рассылка</Table.Th>{STEPS.map((k) => <Table.Th key={k} ta="right">{d.labels[k]}</Table.Th>)}
                  <Table.Th ta="right">В запись</Table.Th><Table.Th ta="right">В приход</Table.Th></Table.Tr></Table.Thead>
                <Table.Tbody>
                  {d.campaigns.map((c) => (
                    <Table.Tr key={c.id}>
                      <Table.Td><Text size="sm" fw={500}>{c.name}</Text><Text size="xs" c="dimmed">{c.vacancy ?? '—'}</Text></Table.Td>
                      {STEPS.map((k) => <Table.Td key={k} ta="right">{c[k]}</Table.Td>)}
                      <Table.Td ta="right" fw={600}>{p(c.conv.booked)}</Table.Td><Table.Td ta="right" fw={600}>{p(c.conv.attended)}</Table.Td>
                    </Table.Tr>
                  ))}
                </Table.Tbody>
              </Table>
            </Paper>
          )}

          <Paper withBorder p="md" style={{ overflowX: 'auto' }}>
            <Text fw={600}>По вакансиям</Text>
            <Text size="xs" c="dimmed" mb="sm">Кандидаты, привязанные к вакансии в период (из рассылок, импорта и написавшие сами)</Text>
            <Table fz="sm" miw={900} highlightOnHover>
              <Table.Thead><Table.Tr><Table.Th>Вакансия</Table.Th><Table.Th ta="right">Кандидатов</Table.Th><Table.Th ta="right">Ответили</Table.Th>
                <Table.Th ta="right">Скрининг</Table.Th><Table.Th ta="right">Записаны</Table.Th><Table.Th ta="right">Пришли</Table.Th>
                <Table.Th ta="right">Не пришли</Table.Th><Table.Th ta="right">Оффер</Table.Th><Table.Th ta="right">Вышли</Table.Th>
                <Table.Th ta="right"><Tooltip label="Пришли / (пришли + не пришли)"><span>Доходимость</span></Tooltip></Table.Th></Table.Tr></Table.Thead>
              <Table.Tbody>
                {d.vacancies.map((v) => (
                  <Table.Tr key={v.id}>
                    <Table.Td fw={500}>{v.vacancy}</Table.Td><Table.Td ta="right">{v.candidates}</Table.Td>
                    <Table.Td ta="right">{v.replied} <Text span size="xs" c="dimmed">{p(v.conv.replied)}</Text></Table.Td>
                    <Table.Td ta="right">{v.fit}</Table.Td>
                    <Table.Td ta="right">{v.booked} <Text span size="xs" c="dimmed">{p(v.conv.booked)}</Text></Table.Td>
                    <Table.Td ta="right">{v.attended}</Table.Td><Table.Td ta="right">{v.no_show}</Table.Td>
                    <Table.Td ta="right">{v.offer}</Table.Td><Table.Td ta="right">{v.hired}</Table.Td><Table.Td ta="right" fw={600}>{p(v.attendance_rate)}</Table.Td>
                  </Table.Tr>
                ))}
                {d.vacancies.length === 0 && <Table.Tr><Table.Td colSpan={10}><Text c="dimmed" size="sm" ta="center">Нет данных за период</Text></Table.Td></Table.Tr>}
              </Table.Tbody>
            </Table>
          </Paper>

          <Paper withBorder p="md" style={{ overflowX: 'auto' }}>
            <Text fw={600}>По рекрутерам</Text>
            <Text size="xs" c="dimmed" mb="sm">Собеседования — в слотах рекрутера за период; время ответа — медиана от сообщения кандидата до ответа рекрутера</Text>
            <Table fz="sm" miw={900} highlightOnHover>
              <Table.Thead><Table.Tr><Table.Th>Рекрутер</Table.Th><Table.Th ta="right">Диалогов</Table.Th><Table.Th ta="right">Ждут ответа</Table.Th>
                <Table.Th ta="right">Сообщений</Table.Th><Table.Th ta="right">Время ответа</Table.Th><Table.Th ta="right">Записано</Table.Th>
                <Table.Th ta="right">Пришли</Table.Th><Table.Th ta="right">Не пришли</Table.Th><Table.Th ta="right">Доходимость</Table.Th>
                <Table.Th ta="right">Оффер</Table.Th><Table.Th ta="right">Вышли</Table.Th></Table.Tr></Table.Thead>
              <Table.Tbody>
                {d.recruiters.map((r) => (
                  <Table.Tr key={r.id}>
                    <Table.Td fw={500}>{r.name}</Table.Td><Table.Td ta="right">{r.dialogs}</Table.Td>
                    <Table.Td ta="right">{r.waiting_now ? <Badge color="orange" variant="light">{r.waiting_now}</Badge> : 0}</Table.Td>
                    <Table.Td ta="right">{r.messages}</Table.Td>
                    <Table.Td ta="right">{r.median_response_min == null ? '—' : r.median_response_min < 1 ? 'меньше минуты' : r.median_response_min < 60 ? `${Math.round(r.median_response_min)} мин` : `${(r.median_response_min / 60).toFixed(1)} ч`}</Table.Td>
                    <Table.Td ta="right">{r.booked}</Table.Td><Table.Td ta="right">{r.attended}</Table.Td><Table.Td ta="right">{r.no_show}</Table.Td>
                    <Table.Td ta="right" fw={600}>{p(r.attendance_rate)}</Table.Td><Table.Td ta="right">{r.offer}</Table.Td><Table.Td ta="right">{r.hired}</Table.Td>
                  </Table.Tr>
                ))}
                {d.recruiters.length === 0 && <Table.Tr><Table.Td colSpan={11}><Text c="dimmed" size="sm" ta="center">Нет данных за период</Text></Table.Td></Table.Tr>}
              </Table.Tbody>
            </Table>
          </Paper>
        </>
      )}
    </Stack>
  );
}

function Tile({ label, value, sub }: { label: string; value: number; sub?: string }) {
  return (
    <Paper withBorder p="sm">
      <Text size="xs" c="dimmed">{label}</Text>
      <Text fz={26} fw={600} lh={1.2}>{value.toLocaleString('ru-RU')}</Text>
      {sub && <Text size="xs" c="dimmed">{sub}</Text>}
    </Paper>
  );
}
