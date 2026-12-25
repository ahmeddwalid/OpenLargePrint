import React from 'react';
import { ProgressInfo } from '../types';
import { useI18n } from '../i18n/i18n';
import { describeProgress } from '../i18n/engineText';

interface ProgressScreenProps {
  progress: ProgressInfo;
  fileName: string;
  onCancel: () => void;
}

export const ProgressScreen: React.FC<ProgressScreenProps> = ({
  progress,
  fileName,
  onCancel,
}) => {
  const { t } = useI18n();
  const elapsed = Math.floor(progress.elapsedSeconds || 0);
  return (
    <section
      className="progress-container"
      aria-labelledby="progress-title"
    >
      <div className="progress-header">
        <div>
          <h2 id="progress-title" style={{ fontSize: '1.5rem', marginBottom: '4px' }}>
            {t('progress.title')}
          </h2>
          <p style={{ color: 'var(--text-secondary)', fontSize: '1rem' }}>
            {fileName}
          </p>
        </div>
        <span
          style={{ fontSize: '1.25rem', fontWeight: 700, color: 'var(--accent-primary)' }}
          aria-hidden="true"
        >
          {progress.percent}%
        </span>
      </div>

      <div
        className="progress-message"
        aria-live="polite"
        aria-atomic="true"
      >
        {describeProgress(t, progress)}
      </div>
      <p style={{ color: 'var(--text-secondary)' }}>
        {t('progress.elapsed', { minutes: Math.floor(elapsed / 60), seconds: elapsed % 60 })}
      </p>

      <div className="progress-bar-wrapper">
        <div
          className="progress-fill"
          style={{ width: `${Math.min(100, Math.max(0, progress.percent))}%` }}
          role="progressbar"
          aria-valuenow={progress.percent}
          aria-valuemin={0}
          aria-valuemax={100}
          aria-label={t('progress.bar_label')}
        />
      </div>

      <div style={{ display: 'flex', justifyContent: 'flex-start', marginTop: '12px' }}>
        <button
          type="button"
          className="secondary-btn"
          onClick={onCancel}
        >
          {t('progress.cancel_conversion')}
        </button>
      </div>
    </section>
  );
};
