-- [TEST] A판 기록을 추출한 뒤 같은 정의로 계산한 임시 표만 집계한다.
SELECT week, feature, teacher_id, classroom_id, count(*) AS count,
       avg(edit_distance) AS avg_edit_distance,
       avg(edit_ratio) AS avg_edit_ratio,
       avg(unchanged::int) AS unchanged_rate,
       percentile_cont(0.5) WITHIN GROUP (ORDER BY seconds_draft_to_confirm)
           AS median_seconds_draft_to_confirm,
       percentile_cont(0.5) WITHIN GROUP (ORDER BY seconds_confirm_to_send)
           AS median_seconds_confirm_to_send
FROM edit_metrics_tmp
GROUP BY week, feature, teacher_id, classroom_id
ORDER BY week, feature, teacher_id, classroom_id;
