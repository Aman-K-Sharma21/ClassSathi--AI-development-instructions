import { Card } from '../../../components/shared';
import styles from '../analytics.module.css';

export interface MetricCardProps {
  label: string;
  value: string | number;
  note?: string;
}

export function MetricCard({ label, value, note }: MetricCardProps) {
  return (
    <Card>
      <div className={styles.metricLabel}>{label}</div>
      <div className={styles.metricValue}>{value}</div>
      {note && <div className={styles.metricNote}>{note}</div>}
    </Card>
  );
}
