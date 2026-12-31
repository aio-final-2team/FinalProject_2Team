package kr.co.yuchion.app;

import android.os.Bundle;
import com.getcapacitor.BridgeActivity;

public class MainActivity extends BridgeActivity {
    @Override
    public void onCreate(Bundle savedInstanceState) {
        registerPlugin(BarColorPlugin.class);
        registerPlugin(SavePhotoPlugin.class);
        super.onCreate(savedInstanceState);
        // 웹뷰 기본 바탕은 흰색이라 첫 화면이 그려지기 전 하얗게 번쩍인다. 앱 바탕색으로 둔다.
        getBridge().getWebView().setBackgroundColor(getResources().getColor(R.color.app_bg, getTheme()));
    }
}
