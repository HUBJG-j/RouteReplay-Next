package lab.route.replay;

import java.util.ArrayList;
import java.util.List;
import java.util.Collections;
import java.security.SecureRandom;

final class Route {
    private static final double EARTH = 6371008.8;
    static final int LIMIT = 30000;

    static final class Point {
        final double lat, lon;
        Point(double lat, double lon) {
            if (!Double.isFinite(lat) || !Double.isFinite(lon) || Math.abs(lat) > 90 || Math.abs(lon) > 180)
                throw new IllegalArgumentException("经纬度超出范围");
            this.lat = lat;
            this.lon = lon;
        }

        double distance(Point b) {
            double dl = Math.toRadians(b.lat - lat);
            double dn = Math.toRadians(b.lon - lon);
            double h = Math.pow(Math.sin(dl/2), 2) + Math.cos(Math.toRadians(lat))
                * Math.cos(Math.toRadians(b.lat)) * Math.pow(Math.sin(dn/2), 2);
            return 2 * EARTH * Math.asin(Math.sqrt(Math.min(1, h)));
        }

        double bearing(Point b) {
            double a1 = Math.toRadians(lat), a2 = Math.toRadians(b.lat), d = Math.toRadians(b.lon-lon);
            return (Math.toDegrees(Math.atan2(Math.sin(d)*Math.cos(a2),
                Math.cos(a1)*Math.sin(a2) - Math.sin(a1)*Math.cos(a2)*Math.cos(d))) + 360) % 360;
        }

        Point move(double meters, double heading) {
            double a = Math.toRadians(lat), o = Math.toRadians(lon), b = Math.toRadians(heading), d = meters/EARTH;
            double sinLat = Math.sin(a)*Math.cos(d) + Math.cos(a)*Math.sin(d)*Math.cos(b);
            double dst = Math.asin(Math.max(-1, Math.min(1, sinLat)));
            double lng = o + Math.atan2(Math.sin(b)*Math.sin(d)*Math.cos(a), Math.cos(d)-Math.sin(a)*Math.sin(dst));
            return new Point(Math.toDegrees(dst), (Math.toDegrees(lng)+540)%360-180);
        }
    }

    static final class Sample {
        final Point point;
        final double bearing;
        Sample(Point point, double bearing) { this.point = point; this.bearing = bearing; }
    }

    private final List<Point> points = new ArrayList<>();
    private final double[] ends;
    final double length;
    final double startOffset;

    static List<Point> varied(List<Point> original, double maximumMeters) {
        if (!Double.isFinite(maximumMeters) || maximumMeters < 0 || maximumMeters > 1000)
            throw new IllegalArgumentException("路线偏移上限为 0–1000 米，0 表示保持原路线");
        List<Point> result = new ArrayList<>();
        SecureRandom random = new SecureRandom();
        double east = 0, north = 0;
        for (int i = 0; i < original.size(); i++) {
            Point point = original.get(i);
            if (i == original.size()-1 && i > 1 && point.distance(original.get(0)) < 0.05) {
                result.add(result.get(0));
                continue;
            }
            double angle = random.nextDouble()*2*Math.PI;
            double distance = maximumMeters*Math.sqrt(random.nextDouble());
            double nextEast = distance*Math.sin(angle), nextNorth = distance*Math.cos(angle);
            east = i == 0 ? nextEast : east*0.4+nextEast*0.6;
            north = i == 0 ? nextNorth : north*0.4+nextNorth*0.6;
            result.add(maximumMeters == 0 ? point : point.move(Math.hypot(east,north),
                Math.toDegrees(Math.atan2(east,north))));
        }
        return result;
    }

    Route(List<Point> raw, boolean loop) {
        this(raw,loop,0,false);
    }

    Route(List<Point> raw, boolean loop, int direction, boolean randomStart) {
        for (Point p : raw) {
            if (points.isEmpty() || points.get(points.size()-1).distance(p) > 0.05) points.add(p);
        }
        if (points.size() < 2) throw new IllegalArgumentException("至少需要两个不同的路线点");
        if (loop) {
            if(points.size()>2 && points.get(0).distance(points.get(points.size()-1))<=0.05)
                points.remove(points.size()-1);
            if(direction!=0) {
                if(points.size()<3) throw new IllegalArgumentException("选择顺逆时针需要至少三个点组成简单闭环");
                Point origin=points.get(0);
                double area=0, scale=Math.cos(Math.toRadians(origin.lat));
                for(int i=0;i<points.size();i++) {
                    Point a=points.get(i),b=points.get((i+1)%points.size());
                    double ax=(a.lon-origin.lon)*scale, ay=a.lat-origin.lat;
                    double bx=(b.lon-origin.lon)*scale, by=b.lat-origin.lat;
                    area+=ax*by-bx*ay;
                }
                if(Math.abs(area)<1e-12) throw new IllegalArgumentException("路线面积过小，无法确定顺逆时针，请调整路线或按选点顺序运行");
                boolean clockwise=area<0;
                if(clockwise!=(direction==1)) Collections.reverse(points.subList(1,points.size()));
            }
            if (points.get(0).distance(points.get(points.size()-1)) > 0.05) points.add(points.get(0));
        } else {
            for (int i=points.size()-2; i>=0; i--) points.add(points.get(i));
        }
        ends = new double[points.size()];
        for (int i=1; i<points.size(); i++) {
            double segment = points.get(i-1).distance(points.get(i));
            if (segment >= 19900000) throw new IllegalArgumentException("两个点相距过远，请增加中间点");
            ends[i] = ends[i-1] + segment;
        }
        length = ends[ends.length-1];
        startOffset=randomStart ? new SecureRandom().nextDouble()*length : 0;
    }

    Sample at(double meters) {
        double d = ((meters+startOffset) % length+length)%length;
        int lo=0, hi=ends.length-1;
        while (hi-lo>1) {
            int mid=(lo+hi)/2;
            if (ends[mid] <= d) lo=mid; else hi=mid;
        }
        Point from=points.get(lo), to=points.get(hi);
        double bearing=from.bearing(to);
        Point p=d == ends[lo] ? from : from.move(d-ends[lo], bearing);
        return new Sample(p, p.distance(to) > 0.01 ? p.bearing(to) : bearing);
    }

    static final class Motion {
        final Pace steady;
        final double rampSeconds, seconds, period, rampDistance, target;

        Motion(Pace requested,double meters,double rampSeconds) {
            target=meters;
            seconds=meters/requested.mean;
            if(!Double.isFinite(rampSeconds) || rampSeconds<0 || rampSeconds>60)
                throw new IllegalArgumentException("起跑加速时长范围为 0–60 秒");
            this.rampSeconds=rampSeconds;
            if(rampSeconds==0) {
                steady=requested; period=requested.period(meters); rampDistance=0;
                return;
            }
            if(rampSeconds>=seconds) throw new IllegalArgumentException("起跑加速时长须小于总用时；短距离请关闭或缩短加速");
            double steadyMean=meters/(seconds-rampSeconds/2);
            if(steadyMean>=requested.max)
                throw new IllegalArgumentException("加速后无法在最高速度内保持平均配速，请缩短加速时长、提高速度上限或关闭加速");
            steady=new Pace(1000/steadyMean,requested.min*3.6,requested.max*3.6);
            rampDistance=steady.mean*rampSeconds/2;
            double remaining=seconds-rampSeconds;
            period=remaining/Math.max(1,Math.round(remaining/30));
        }

        double speed(double elapsed) {
            double t=Math.max(0,Math.min(seconds,elapsed));
            if(rampSeconds>0 && t<rampSeconds)
                return steady.mean*(1-Math.cos(Math.PI*t/rampSeconds))/2;
            return steady.speed(t-rampSeconds,period);
        }

        double distance(double elapsed) {
            double t=Math.max(0,Math.min(seconds,elapsed));
            if(t>=seconds) return target;
            if(rampSeconds>0 && t<rampSeconds)
                return steady.mean*(t/2-rampSeconds*Math.sin(Math.PI*t/rampSeconds)/(2*Math.PI));
            return rampDistance+steady.distance(t-rampSeconds,period);
        }
    }

    static final class Pace {
        final double mean, min, max;

        static Pace fromPace(double seconds) {
            if(!Double.isFinite(seconds) || seconds<36 || seconds>3600)
                throw new IllegalArgumentException("配速范围为 0:36–60:00 / km");
            double mean=3600/seconds;
            double fraction=Math.min(.05,Math.max(0,1-mean/100));
            return new Pace(seconds,mean/(1+fraction),Math.min(100,mean/(1-fraction)));
        }

        Pace(double secondsPerKm, double minKmh, double maxKmh) {
            mean = 1000/secondsPerKm;
            min = minKmh/3.6;
            max = maxKmh/3.6;
            if (!(Double.isFinite(min) && Double.isFinite(max) && min > 0
                    && min <= mean && mean <= max && max <= 100/3.6)) {
                throw new IllegalArgumentException("速度区间须包含目标速度，且在 0–100 km/h 内");
            }
            if (min != max && !(min < mean && mean < max))
                throw new IllegalArgumentException("需要波动时，目标速度必须位于区间内部");
        }

        double period(double meters) {
            double duration=meters/mean;
            return duration/Math.max(1,Math.round(duration/30));
        }

        private double positiveDuration(double period) { return period*(mean-min)/(max-min); }

        double speed(double seconds,double period) {
            if (min==max) return mean;
            double t=seconds%period, positive=positiveDuration(period);
            if(t<positive) return mean+(max-mean)*wave(t/positive);
            return mean-(mean-min)*wave((t-positive)/(period-positive));
        }

        double distance(double seconds,double period) {
            if (min==max) return mean*seconds;
            double t=seconds%period, positive=positiveDuration(period);
            if(t<positive) return mean*seconds+(max-mean)*positive*integral(t/positive);
            double negative=period-positive;
            return mean*seconds+(max-mean)*positive*0.5-(mean-min)*negative*integral((t-positive)/negative);
        }

        private static double wave(double x) { return (1-Math.cos(2*Math.PI*x))*0.5; }
        private static double integral(double x) { return x*0.5-Math.sin(2*Math.PI*x)/(4*Math.PI); }
    }
}
