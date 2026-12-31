package cn.example.qingzhu;

import android.app.Activity;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Paint;
import android.graphics.Path;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.os.Bundle;
import android.view.Gravity;
import android.view.View;
import android.view.WindowInsets;
import android.view.animation.DecelerateInterpolator;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.TextView;

// Original, offline test fixture. Only this in-repository application is packaged.
public final class MainActivity extends Activity {
    private static final String[] TABS = {"项目概览", "我的任务", "团队统计", "近期日程"};
    private static final String[][] ROWS = {
        {"春季展览", "图书角搭建", "夏日读书会"},
        {"整理参展清单", "复核物料预算", "预约活动场地"},
        {"林荫组", "青竹组", "白露组"},
        {"布展协调会", "阅读分享", "活动复盘"}
    };
    private static final String[][] DETAILS = {
        {"项目筹备  ·  林荫组", "采购阶段  ·  青竹组", "报名阶段  ·  白露组"},
        {"今天  09:30", "今天  14:00", "明天  10:00"},
        {"完成 6 项，共 10 项", "完成 8 项，共 10 项", "完成 3 项，共 10 项"},
        {"周三  10:00 · 展览厅", "周四  14:00 · 图书角", "周五  16:30 · 会议室"}
    };
    private static final String[] COLORS = {"#16735C", "#315FA7", "#954922"};
    private static final String[] PAPERS = {"#DEF4EA", "#E6EEFC", "#FFEDDB"};
    private static final int[] COUNTS = {6, 8, 3};
    private final TextView[] tabs = new TextView[TABS.length];
    private TextView title;
    private LinearLayout list;

    private int dp(int n) {
        return Math.round(n * getResources().getDisplayMetrics().density);
    }
    private GradientDrawable fill(String color, int radius) {
        GradientDrawable surface = new GradientDrawable();
        surface.setColor(Color.parseColor(color));
        surface.setCornerRadius(dp(radius));
        return surface;
    }
    private TextView label(String text, int sp, String color, boolean bold) {
        TextView v = new TextView(this);
        v.setText(text);
        v.setTextColor(Color.parseColor(color));
        v.setTextSize(sp);
        v.setIncludeFontPadding(false);
        v.setGravity(Gravity.CENTER_VERTICAL);
        if (bold) v.setTypeface(Typeface.DEFAULT_BOLD);
        return v;
    }
    private LinearLayout stack(boolean vertical) {
        LinearLayout v = new LinearLayout(this);
        v.setOrientation(vertical ? LinearLayout.VERTICAL : LinearLayout.HORIZONTAL);
        v.setGravity(Gravity.CENTER_VERTICAL);
        return v;
    }
    private void select(int index) {
        title.setText(TABS[index]);
        for (int i = 0; i < TABS.length; i++) {
            tabs[i].setSelected(i == index);
            tabs[i].setBackground(fill(i == index ? "#FFFFFF" : "#E3EFEB", 12));
            tabs[i].setTextColor(Color.parseColor(i == index ? "#075843" : "#47625D"));
        }
        list.removeAllViews();
        for (int n = 0; n < 3; n++) {
            LinearLayout card = stack(false);
            card.setBackground(fill("#FFFFFF", 19));
            card.setPadding(dp(18), 0, dp(18), 0);
            TextView number = label("0" + (n + 1), 16, COLORS[n], true);
            number.setGravity(Gravity.CENTER);
            number.setBackground(fill(PAPERS[n], 14));
            card.addView(number, dp(46), dp(46));
            LinearLayout content = stack(true);
            content.setPadding(dp(16), 0, 0, 0);
            content.addView(label(ROWS[index][n], 19, "#143732", true), -1, dp(34));
            content.addView(label(DETAILS[index][n], 14, "#506965", false), -1, dp(25));
            card.addView(content, new LinearLayout.LayoutParams(0, -2, 1));
            if (index == 2) {
                TextView rate = label((COUNTS[n] * 10) + "%", 17, COLORS[n], true);
                card.addView(rate);
                FrameLayout meter = new FrameLayout(this);
                meter.setBackground(fill(PAPERS[n], 4));
                View bar = new View(this);
                bar.setBackground(fill(COLORS[n], 4));
                meter.addView(bar, dp(18 * COUNTS[n]), dp(5));
                content.addView(meter, dp(180), dp(5));
            }
            LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(-1, dp(106));
            p.setMargins(0, 0, 0, dp(14));
            list.addView(card, p);
        }
        list.animate().cancel();
        list.setTranslationY(dp(6));
        list.setAlpha(0.75f);
        list.animate().translationY(0).alpha(1).setDuration(180)
            .setInterpolator(new DecelerateInterpolator()).start();
    }

    @Override public void onCreate(Bundle saved) {
        super.onCreate(saved);
        getWindow().setDecorFitsSystemWindows(false);
        LinearLayout root = stack(true);
        root.setGravity(Gravity.TOP);
        root.setBackgroundColor(Color.parseColor("#F2F7F5"));
        FrameLayout hero = new FrameLayout(this);
        hero.setBackgroundColor(Color.parseColor("#103F38"));
        hero.addView(new View(this) {
            @Override protected void onDraw(Canvas canvas) {
                Paint p = new Paint(Paint.ANTI_ALIAS_FLAG);
                canvas.translate(getWidth() - dp(79), dp(91));
                for (int i = 0; i < 3; i++) {
                    canvas.rotate(34);
                    p.setColor(Color.parseColor(new String[]{"#27775F", "#4DB18D", "#BCEDC8"}[i]));
                    Path leaf = new Path();
                    leaf.moveTo(0, dp(46));
                    leaf.quadTo(dp(-36), 0, 0, dp(-60));
                    leaf.quadTo(dp(30), 0, 0, dp(46));
                    canvas.drawPath(leaf, p);
                }
            }
        }, -1, -1);
        LinearLayout heading = stack(true);
        heading.setPadding(dp(24), dp(16), 0, 0);
        heading.addView(label("青竹   /   移动工作区", 15, "#BBE8D9", true), -1, dp(40));
        title = label("", 33, "#FFFFFF", true);
        title.setAccessibilityHeading(true);
        heading.addView(title, -1, dp(58));
        hero.addView(heading, -1, -1);
        root.addView(hero, -1, dp(178));
        LinearLayout nav = stack(false);
        nav.setBackground(fill("#E3EFEB", 15));
        nav.setPadding(dp(4), dp(4), dp(4), dp(4));
        for (int i = 0; i < TABS.length; i++) {
            final int slot = i;
            TextView tab = label(TABS[i], 15, "#075843", true);
            tab.setGravity(Gravity.CENTER);
            tab.setFocusable(true);
            tab.setOnClickListener(new View.OnClickListener() {
                @Override public void onClick(View v) { select(slot); }
            });
            tabs[i] = tab;
            nav.addView(tab, new LinearLayout.LayoutParams(0, dp(48), 1));
        }
        LinearLayout.LayoutParams margin = new LinearLayout.LayoutParams(-1, -2);
        margin.setMargins(dp(20), dp(22), dp(20), dp(18));
        root.addView(nav, margin);
        list = stack(true);
        list.setPadding(dp(20), 0, dp(20), 0);
        root.addView(list, -1, -2);
        TextView footer = label("青竹工作区  ·  自有应用演练数据", 13, "#506B63", false);
        footer.setGravity(Gravity.CENTER);
        root.addView(footer, -1, dp(56));
        setContentView(root);
        getWindow().getInsetsController().hide(WindowInsets.Type.systemBars());
        select(0);
    }
}
