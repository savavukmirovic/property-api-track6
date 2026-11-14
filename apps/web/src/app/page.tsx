import { PanelPattern } from "@/features/property/PanelPattern";
import { SearchBox } from "@/features/search/SearchBox";

import styles from "./page.module.css";

type HomePageProps = {
  searchParams: Promise<{ q?: string | string[] }>;
};

export default async function HomePage({
  searchParams,
}: HomePageProps): Promise<React.ReactElement> {
  const params = await searchParams;
  const query = typeof params.q === "string" ? params.q : "";

  return (
    <main className={styles.main}>
      <h1 className={styles.title}>NYC Due Diligence</h1>
      <SearchBox query={query} />
      <section className={styles.stack}>
        <h2 className={styles.sectionTitle}>Panel pattern</h2>
        <p className={styles.lede}>
          Reference for the four panel states. These are not a property.
        </p>
        <PanelPattern />
      </section>
    </main>
  );
}
