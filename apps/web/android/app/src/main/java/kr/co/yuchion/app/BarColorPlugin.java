package kr.co.yuchion.app;

import android.graphics.Color;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;

/** 상태 표시줄·아래 제스처 막대 뒤에 보이는 바탕색을 화면 모드에 맞춰 바꾼다 */
@CapacitorPlugin(name = "BarColor")
public class BarColorPlugin extends Plugin {
    @PluginMethod
    public void set(PluginCall call) {
        String color = call.getString("color");
        if (color == null) {
            call.reject("color가 없어요");
            return;
        }
        getActivity().runOnUiThread(() -> {
            try {
                getActivity().getWindow().getDecorView().setBackgroundColor(Color.parseColor(color));
                call.resolve();
            } catch (IllegalArgumentException e) {
                call.reject("색을 읽지 못했어요");
            }
        });
    }
}
