import { CheckoutPage } from "@/pages/checkout";
import styles from "./App.module.css";

/** 应用外壳：标题栏 + 内容区。 */
export function App() {
  return (
    <div className={styles.shell}>
      <header className={styles.header}>myapp</header>
      <main className={styles.main}>
        <CheckoutPage />
      </main>
    </div>
  );
}
