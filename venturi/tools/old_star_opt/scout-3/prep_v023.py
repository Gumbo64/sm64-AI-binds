#!/usr/bin/env python3
"""Prepare V023 BBH:S1 continuous JP prefix from chain/v022.m64 with local course-level unpaired DIALOG_107 flush."""
import math
import os
import sys

sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
from sm64_binds import SM64GameGenerator
import jp_core as C

OUT_DIR = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/old_star_opt/scout-3"


class CourseDialogLockstep(C.LockstepSession):
    """Local LockstepSession subclass that allows section 0B unpaired DIALOG_ACTS flush inside courses too (for V023 BBH DIALOG_107)."""

    def step_once(self):
        su, sj = self.su, self.sj
        # 0. Paired NPC/Automatic dialog cutscene exit sync (identical to jp_core.py:531-557)
        u_in_d = su.in_blocking_dialog() or (su.action in C.DIALOG_ACTS)
        j_in_d = sj.in_blocking_dialog() or (sj.action in C.DIALOG_ACTS)
        if u_in_d and j_in_d:
            self.in_paired_npc_dlg = True
        if self.in_paired_npc_dlg:
            if u_in_d and not j_in_d and not sj.in_blocking_dialog():
                guard = 0
                while guard < 120 and self.u_idx < len(self.us_pads):
                    if not (su.in_blocking_dialog() or su.action in C.DIALOG_ACTS):
                        break
                    self._step_us()
                    guard += 1
                self.in_paired_npc_dlg = False
                return
            elif j_in_d and not u_in_d and not su.in_blocking_dialog():
                guard = 0
                while guard < 120:
                    if not (sj.in_blocking_dialog() or sj.action in C.DIALOG_ACTS):
                        break
                    self._step_jp(C.dialog_mash_pad(sj, self.prev_jp_btn))
                    guard += 1
                self.in_paired_npc_dlg = False
                return
            elif not u_in_d and not j_in_d:
                self.in_paired_npc_dlg = False

        # 0B. Unpaired JP dialog flush ALSO allowed in courses (for V023 BBH DIALOG_107; do NOT flush unpaired US dialogs before section 1's 6f pairing window!)
        if (sj.action in C.DIALOG_ACTS) and (su.action not in C.DIALOG_ACTS) and not su.in_blocking_dialog() and sj.level == su.level:
            guard = 0
            while guard < 180 and ((sj.action in C.DIALOG_ACTS) or sj.in_blocking_dialog() or (sj.time_stop & 0x48)):
                self._step_jp(C.dialog_mash_pad(sj, self.prev_jp_btn))
                guard += 1
            self.busy_adjusts += 1
            return

        return super().step_once()


def main():
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    us_gen = SM64GameGenerator.from_file(C.US_ROM)

    hdr, v022_pads = C.load_m64("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port/chain/v022.m64")
    _, v023_cur = C.load_m64("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port/chain/v023.m64")
    _, us_all = C.load_m64(C.US_M64)

    g_jp = jp_gen.create_game()
    for p in v022_pads:
        g_jp.step_game(p)
    sj = C.FastState(g_jp, C.JP)
    print(f"End of v022.m64 (JP): f={len(v022_pads)} (cur v023={len(v023_cur)}, visit_len={len(v023_cur)-len(v022_pads)}) lvl={sj.level}.{sj.area} st={sj.stars} pos={sj.pos} act=0x{sj.action:08x}")

    # Progress.json says V022 us_f=29316, V023 us_f=31158
    g_us = us_gen.create_game()
    for i in range(29316):
        g_us.step_game(us_all[i])
    su = C.FastState(g_us, C.US)
    print(f"US @ 29316: lvl={su.level}.{su.area} st={su.stars} pos={su.pos} act=0x{su.action:08x}")

    jp_out = list(v022_pads)
    sess = CourseDialogLockstep(g_us, 29316, g_jp, us_all, jp_pads_out=jp_out, prev_jp_btn=v022_pads[-1].button, jp_gen=jp_gen)

    best_spawn_j = None
    first_div = False
    while sess.u_idx < 31158:
        sess.step_once()
        u = sess.u_idx
        d = math.dist(sess.sj.pos, sess.su.pos)
        if not first_div and u >= 29900 and (d > 5.0 or sess.sj.coins != sess.su.coins):
            first_div = True
            print(f"  FIRST_DIV u={u} j={len(sess.jp_pads)} df={len(sess.jp_pads)-len(v022_pads)-(u-29316):+d} d={d:.1f} JP=({sess.sj.pos[0]:.0f},{sess.sj.pos[1]:.0f},{sess.sj.pos[2]:.0f},0x{sess.sj.action:08x},c={sess.sj.coins}) US=({sess.su.pos[0]:.0f},{sess.su.pos[1]:.0f},{sess.su.pos[2]:.0f},0x{sess.su.action:08x},c={sess.su.coins})")
        if u in (29904, 30010, 30365, 30450, 30550, 30650, 30765, 30800, 30900, 31041, 31157):
            print(f"  u={u} j={len(sess.jp_pads)} df={len(sess.jp_pads)-len(v022_pads)-(u-29316):+d} d={d:.1f} JP=({sess.sj.pos[0]:.0f},{sess.sj.pos[1]:.0f},{sess.sj.pos[2]:.0f},0x{sess.sj.action:08x},c={sess.sj.coins},st={sess.sj.stars}) US=(c={sess.su.coins},st={sess.su.stars})")
        if u == 30365 and sess.sj.level == 4:
            C.save_m64(os.path.join(OUT_DIR, "v023_prefix_boo1.m64"), hdr, list(sess.jp_pads))
            print(f"  SAVED Boo1 prefix at u={u} -> j={len(sess.jp_pads)} (df={len(sess.jp_pads)-len(v022_pads)-(u-29316):+d})!")
        # Track when 5th Ghost Hunt Boo dialog (108, around u=30761) finishes and Big Boo is active!
        if u == 30765 and sess.sj.level == 4:
            best_spawn_j = len(sess.jp_pads)
            C.save_m64(os.path.join(OUT_DIR, "v023_prefix_bigboo.m64"), hdr, list(sess.jp_pads))
            print(f"  SAVED Big Boo active prefix at u={u} -> j={best_spawn_j} (df={best_spawn_j-len(v022_pads)-(u-29316):+d})!")

    print(f"Final u={sess.u_idx} j={len(sess.jp_pads)} JP st={sess.sj.stars} lvl={sess.sj.level}.{sess.sj.area} bbh=0x{sess.sj.course_stars[4]:02x} d={math.dist(sess.sj.pos, sess.su.pos):.1f}")
    if sess.sj.stars == 27 and sess.sj.level == 26:
        out_full = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/runs/old_star_opt/scout-3/v023_bbh_s1_opt.m64"
        C.save_m64(out_full, hdr, sess.jp_pads)
        print(f"DIRECT PASS!! Saved {out_full}!")


if __name__ == "__main__":
    main()
