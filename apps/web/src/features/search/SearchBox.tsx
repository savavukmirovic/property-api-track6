import styles from "./SearchBox.module.css";

export function SearchBox({ query }: { query: string }): React.ReactElement {
  return (
    <form role="search" method="get" className={styles.form}>
      <label htmlFor="address">Search an address or BBL</label>
      <input
        id="address"
        name="q"
        type="text"
        autoComplete="off"
        defaultValue={query}
        className={styles.input}
      />
      <button type="submit" className={styles.button}>
        Search
      </button>
      <p className={styles.help}>
        Match confidence is visible before you click. Due diligence on the wrong building is the
        expensive mistake.
      </p>
    </form>
  );
}
