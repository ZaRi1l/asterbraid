// TS 테스트 실행기(M2-DESIGN §13). tests/suites.json의 paseo-node-test가 부른다.
//   node integrations/paseo/test/run.ts <python>
// process.argv[2](python 경로)를 ASTERBRAID_TEST_PYTHON으로 넣고
// `node --test --test-reporter=tap integrations/paseo/test/*.test.ts`를 같은 cwd·stdio 상속으로 실행한다.
// 종료 코드는 자식 그대로다. 테스트는 Python이 필요하면 이 변수만 쓴다.
import { spawnSync } from "node:child_process";

const python = process.argv[2];
if (!python) {
  console.error("usage: node integrations/paseo/test/run.ts <python>");
  process.exit(2);
}
const child = spawnSync(process.execPath, ["--test", "--test-reporter=tap", "integrations/paseo/test/*.test.ts"], {
  cwd: process.cwd(),
  stdio: "inherit",
  env: { ...process.env, ASTERBRAID_TEST_PYTHON: python },
});
if (child.error) {
  console.error(`run.ts: cannot start node --test: ${child.error.message}`);
  process.exit(2);
}
process.exit(child.status ?? 1);
