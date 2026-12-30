import { useData } from "../../packages/ui/api";
import { Back, Feedback, Loading } from "../../packages/ui/common";
export function Guide({ id }: { id: string }) {
  const q = useData<{ caseNo: string; agency: string; instructions: string }>(
    "/me/results/" + id + "/guide",
  );
  return (
    <main className="narrow">
      <Back href="/me">我的需求</Back>
      <section className="panel stack">
        <h1>本人领取指引</h1>
        {q.loading && <Loading />}
        <Feedback error={q.error} retry={() => q.reload()} />
        {q.data && (
          <>
            <h2>{q.data.agency}</h2>
            <p>办件号　{q.data.caseNo}</p>
            <p>{q.data.instructions}</p>
          </>
        )}
      </section>
    </main>
  );
}
