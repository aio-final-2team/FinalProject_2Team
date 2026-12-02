import { Button } from "@/components/Button";

/** 카드 안에서 작게 보이는 오류 안내. 화면 전체를 막지 않고, 직접 적는 길을 같이 알려 준다 */
export function QueryErrorInline({ text, onRetry }: { text: string; onRetry?: () => void }) {
  return (
    <div role="alert" className="grid gap-2 rounded-2xl border-[1.5px] border-dashed border-line bg-page p-4 text-footnote text-ink2">
      <p>{text}</p>
      {onRetry && (
        <Button type="button" variant="tinted" size="sm" className="w-fit" onClick={onRetry}>
          다시 불러오기
        </Button>
      )}
    </div>
  );
}
