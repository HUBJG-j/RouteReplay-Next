package lab.route.replay;

import java.util.Arrays;

public final class RouteTest {
    private static void close(double actual,double expected,double tolerance,String msg) {
        if(!Double.isFinite(actual) || Math.abs(actual-expected)>tolerance)
            throw new AssertionError(msg+": expected "+expected+"; got "+actual);
    }
    public static void main(String[] args) {
        Route.Point a=new Route.Point(30,114);
        Route.Point b=a.move(80,90);
        Route.Point c=b.move(60,0);
        Route ring=new Route(Arrays.asList(a,b,c),true);
        Route returnTrip=new Route(Arrays.asList(a,b,c),false);
        close(ring.length,240,0.005,"loop joins last to first");
        close(returnTrip.length,280,0.005,"out and back retraces every segment");
        close(ring.at(140).point.distance(c),0,0.001,"loop reaches third point");
        close(ring.at(190).point.distance(a),50,0.005,"loop progresses across closing segment");
        close(returnTrip.at(190).point.distance(c),50,0.005,"out and back reverses the final outward segment");
        close(returnTrip.at(330).point.distance(returnTrip.at(50).point),0,0.005,"repeat and partial finish");
        Route.Point cross = new Route.Point(0,179.999).move(250,90);
        if(cross.lon>=0) throw new AssertionError("must cross antimeridian");
        Route.Pace p=new Route.Pace(360,9.5,10.5);
        Route.Pace derived=Route.Pace.fromPace(360);
        close(1000/derived.max,342,1e-10,"fast pace bound");
        close(1000/derived.min,378,1e-10,"slow pace bound");
        for(double seconds:new double[]{36,36.001,37,60,360,3600}) {
            Route.Pace q=Route.Pace.fromPace(seconds);
            double meters=2345.67, end=meters/q.mean;
            close(q.distance(end,q.period(meters)),meters,1e-8,"derived interval preserves distance");
            if(q.max*3.6>100.000000001) throw new AssertionError("speed cap");
        }
        close(p.speed(7.5,30)*3.6,10.5,1e-12,"maximum speed");
        close(p.speed(22.5,30)*3.6,9.5,1e-12,"minimum speed");
        Route.Pace skewed=new Route.Pace(360,8,10.5);
        close(skewed.speed(12,30)*3.6,10.5,1e-12,"asymmetric maximum");
        close(skewed.speed(27,30)*3.6,8,1e-12,"asymmetric minimum");
        double target=301.234, duration=target/skewed.mean, period=skewed.period(target);
        close(skewed.distance(duration,period),target,1e-8,"arbitrary finish preserves average pace");
        try { new Route.Pace(360,12,13); throw new AssertionError("out-of-bounds target accepted"); }
        catch (IllegalArgumentException expected) { }
        System.out.println("Route verification passed: loop, out and back, repeat, speed bounds, mean, and exact distance.");
    }
}
