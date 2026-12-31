# SPDX-License-Identifier: Apache-2.0
"""Partes de tools/check_sepolicy.py que não precisam das árvores do Android.

A compilação de verdade traz os próprios controles negativos e roda em um workspace.
"""
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import check_sepolicy  # noqa: E402

# O checkpolicy escreve os atributos e as exceções da política binária neste formato.
CIL = """;; comentário (ignorado)
(type init)(type rild)(type modem)(type app_a)(type app_b)(type bloco)(type outro)
(typeattribute app)(typeattributeset app (app_a app_b ))
(typeattribute todos)(typeattributeset todos (all ))
(typeattribute menos)(typeattributeset menos (and (todos ) (not (app rild ))))
(typeattribute disco)(typeattributeset disco (bloco ))
(allow app bloco (blk_file (read getattr)))
(allow modem disco (blk_file (read write)))
(allow menos outro (blk_file (append)))
(allow app_b outro (file (write)))
"""


class Sepolicy(unittest.TestCase):
    def test_quem_pode(self):
        types, who = check_sepolicy.load_policy(CIL)
        self.assertEqual(len(types), 7)
        self.assertEqual(who("bloco", "blk_file", {"write", "append"}), {"modem"})
        self.assertEqual(who("bloco", "blk_file", {"read"}), {"modem", "app_a", "app_b"})
        self.assertEqual(who("outro", "blk_file", {"write", "append"}), {"init", "modem", "bloco", "outro"})
        self.assertEqual(who("outro", "file", {"write"}), {"app_b"})
        self.assertEqual(who("nada", "file", {"write"}), set())

    def test_ordem_dos_arquivos(self):
        with tempfile.TemporaryDirectory(prefix="r8q-sepolicy-") as name:
            top = Path(name)
            for f in ("system/sepolicy/flagging/flagging_macros", "a/users", "a/b.te", "a/attributes", "a/roles", "b/a.te", "b/global_macros"):
                (top / f).parent.mkdir(parents=True, exist_ok=True)
                (top / f).write_text("")
            found = check_sepolicy.sources(top, ["users", "*.te", "attributes", "roles", "global_macros"], ["a", "b"])
            self.assertEqual([p.name for p in found], ["flagging_macros", "global_macros", "b.te", "attributes", "a.te", "roles", "users"])
            with self.assertRaises(SystemExit):
                check_sepolicy.sources(top, ["*.te"], ["a", "falta"])


if __name__ == "__main__":
    unittest.main()
