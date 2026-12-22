import { FeedbackReview } from "@/components/feedback/FeedbackReview";
import { PageScroll } from "@/components/PageScroll";

/** "Zgłoszenia": what the team reported with "Zgłoś błąd", to approve or reject. */
export function ZgloszeniaPage() {
  return (
    <PageScroll label="Zgłoszenia">
      <div className="mx-auto max-w-3xl p-4 md:p-6">
        <h1 className="text-xl font-semibold">Zgłoszenia</h1>
        <p className="mt-1 mb-4 text-sm text-muted-foreground">
          Błędy zgłoszone na kartach lokalizacji. Zatwierdzony „Teren zabudowany” usuwa lokalizację z wyników, także po
          kolejnym wyszukiwaniu. Pozostałe powody nie zmieniają punktacji.
        </p>
        <FeedbackReview />
      </div>
    </PageScroll>
  );
}
